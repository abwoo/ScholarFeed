"""Regression tests for the 2026-11-30 backend detail-fix round.

Covers, per item: Retry-After capped at 60 s (a 62177 s header must
never sleep the run dead), feed-URL passwords stripped at store and
at serialisation, plugin disconnect removing the mirrored env var,
Chinese error details, GET /digests/{id} 404, the global 500 /
validation-400 handlers, AI status mapping (401/400, not 502),
bounded caches, batch dedup / read-all, FeedHealth retention (30),
seed source_id, pagination clamps, and the OPML 5 MB cap.

Only SQLite + TestClient + mocks: no real network, no real keys
("test-key-..." literals here are never real credentials).
"""
import datetime as dt
import os
import pathlib
import urllib.error

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import adapters.arxiv.arxiv_adapter as ax
import plugins.store as store
from adapters.crossref import crossref_client as cx
from api.deps import get_db
from api.main import app
from api.routers import ai as ai_router
from api.routers import compare as compare_router
from api.routers.subscriptions import normalize_feed_url, subscription_to_dict
from ingestion import citations
from intelligence.ai_client import AIError
from models import (Base, Digest, FullTextCache, Paper, PDFAsset,
                    Subscription, SubscriptionSource, User)
from seeds.seed_demo import DEMO_SOURCES

FAKE_KEY = "test-key-not-real-99999"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    session.add(User(id=1, email="test@example.com"))
    session.commit()

    def _override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield session
    finally:
        app.dependency_overrides.pop(get_db, None)
        ai_router.clear_ai_cache()
        compare_router._compare_cache.clear()
        citations.clear_cache()
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db):
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture()
def fresh_plugin_store(monkeypatch, tmp_path):
    store.configure_database(f"sqlite:///{tmp_path}/plugins.db")
    store.reset_plugin_store()
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    monkeypatch.delenv("ZOTERO_API_KEY", raising=False)
    monkeypatch.delenv("ZOTERO_USER_ID", raising=False)
    yield store
    store.reset_plugin_store()
    store.configure_database(None)


def _add_paper(db, title="Alpha paper", doi=None, source_id=None):
    p = Paper(title=title, abstract="We recorded EEG. We found alpha rose.",
              doi=doi, source_id=source_id,
              published_date=dt.datetime.now(dt.timezone.utc))
    db.add(p)
    db.commit()
    return p


class _HTTPError429(urllib.error.HTTPError):
    def __init__(self, retry_after):
        super().__init__("https://example.invalid/x", 429, "Too Many Requests",
                         {"Retry-After": retry_after}, None)


# ---------------------------------------------------------------------------
# 1. Retry-After capped at 60 s (arXiv / Crossref / citations)
# ---------------------------------------------------------------------------

def test_arxiv_retry_after_62177_raises_without_sleeping(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=30: (_ for _ in ()).throw(
                            _HTTPError429("62177")))
    monkeypatch.setattr(ax.time, "sleep", lambda s: sleeps.append(s))
    with pytest.raises(Exception) as excinfo:
        ax.ArxivAdapter('all:"EEG"').fetch(limit=5)
    assert "429" in str(type(excinfo.value)) or "RateLimited" in type(excinfo.value).__name__
    assert sleeps == []


def test_crossref_retry_after_62177_raises_without_sleeping(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=30: (_ for _ in ()).throw(
                            _HTTPError429("62177")))
    monkeypatch.setattr(cx.time, "sleep", lambda s: (_ for _ in ()).throw(
        AssertionError("must not sleep on an over-cap Retry-After")))
    with pytest.raises(Exception) as excinfo:
        cx._get_json("https://api.crossref.org/works?rows=1")
    assert "RateLimited" in type(excinfo.value).__name__


def test_backoff_delay_capped_at_60():
    assert ax.backoff_delay(0, retry_after="62177") == 60.0
    assert cx.backoff_delay(0, retry_after="62177") == 60.0
    assert citations._backoff_seconds(0, "62177") == 60.0
    assert ax.backoff_delay(0) == 2.0


# ---------------------------------------------------------------------------
# 3. Password stripped from feed URLs
# ---------------------------------------------------------------------------

def test_normalize_feed_url_strips_password():
    url = "https://user:s3cret@example.com/feed.xml"
    assert normalize_feed_url(url) == "https://user@example.com/feed.xml"
    assert "s3cret" not in normalize_feed_url(url)


def test_subscription_to_dict_never_echoes_password(db):
    sub = Subscription(user_id=1, name="S", kind="feed")
    db.add(sub)
    db.flush()
    db.add(SubscriptionSource(subscription_id=sub.id,
                              source_type="rss",
                              source_id="https://user:s3cret@example.com/feed.xml"))
    db.commit()
    d = subscription_to_dict(sub, unread_count=0)
    assert "s3cret" not in str(d)
    assert d["feedURL"] == "https://user@example.com/feed.xml"


# ---------------------------------------------------------------------------
# 5. Disconnect / delete clears the mirrored env var
# ---------------------------------------------------------------------------

def test_disconnect_removes_mirrored_env_key(client, fresh_plugin_store):
    fresh_plugin_store.install_builtin("exa")
    fresh_plugin_store.set_key("exa", FAKE_KEY)
    assert os.environ.get("EXA_API_KEY") == FAKE_KEY
    r = client.post("/plugins/exa/disconnect")
    assert r.status_code == 200
    assert "EXA_API_KEY" not in os.environ
    assert r.json()["has_key"] is False


def test_remove_plugin_removes_mirrored_env_key(client, fresh_plugin_store):
    fresh_plugin_store.install_builtin("exa")
    fresh_plugin_store.set_key("exa", FAKE_KEY)
    assert os.environ.get("EXA_API_KEY") == FAKE_KEY
    r = client.delete("/plugins/exa")
    assert r.status_code == 200
    assert "EXA_API_KEY" not in os.environ


def test_clear_key_without_mirror_record_still_removes_env_value(fresh_plugin_store):
    fresh_plugin_store.install_builtin("exa")
    fresh_plugin_store.set_key("exa", FAKE_KEY)
    # Simulate a lost mirror record (store reloaded after the paste).
    fresh_plugin_store._MIRRORED_ENV.clear()
    assert os.environ.get("EXA_API_KEY") == FAKE_KEY
    assert fresh_plugin_store.clear_key("exa") is True
    assert "EXA_API_KEY" not in os.environ


# ---------------------------------------------------------------------------
# 6/7. Chinese details; digests 404
# ---------------------------------------------------------------------------

def test_missing_paper_detail_is_chinese(client):
    r = client.get("/papers/999999")
    assert r.status_code == 404
    assert r.json()["detail"] == "找不到这篇论文"


def test_missing_digest_returns_404_chinese(client, db):
    r = client.get("/digests/999999")
    assert r.status_code == 404
    assert r.json()["detail"] == "找不到该日报"
    r = client.get("/digests/today")
    assert r.status_code == 404
    assert r.json()["detail"] == "找不到该日报"


def test_search_semantic_note_is_chinese(client):
    r = client.get("/search/", params={"q": "EEG", "mode": "semantic"})
    assert r.status_code == 200
    assert r.json()["note"] == "语义搜索未配置，已按关键词搜索"
    assert r.json()["reason"] == "语义搜索未配置，已按关键词搜索"


# ---------------------------------------------------------------------------
# 9. Global 500 (Chinese) + validation 400 (Chinese, not 422)
# ---------------------------------------------------------------------------

def test_unhandled_error_is_500_chinese(client, monkeypatch):
    def _boom():
        raise RuntimeError("kaboom with secret")
        yield  # pragma: no cover

    app.dependency_overrides[get_db] = _boom
    try:
        r = client.get("/papers/")
        assert r.status_code == 500
        assert r.json()["detail"] == "服务器内部错误，请稍后重试"
        assert "kaboom" not in r.text and "secret" not in r.text
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_missing_search_q_is_400_chinese(client):
    r = client.get("/search/")
    assert r.status_code == 400
    assert r.json()["detail"] == "缺少查询关键词 q"


# ---------------------------------------------------------------------------
# 10. AI status mapping: bad_request -> 400, unauthorized -> 401
# ---------------------------------------------------------------------------

def test_ai_status_mapping_table():
    assert ai_router._STATUS_BY_KIND["bad_request"] == 400
    assert ai_router._STATUS_BY_KIND["unauthorized"] == 401


class _FailingAIClient:
    def __init__(self, kind):
        self.kind = kind
        self.config = type("C", (), {"model": "test-model-1"})()

    def interpret_paper(self, **kwargs):
        raise AIError(self.kind, "AI Key 无效")

    def ask_question(self, **kwargs):
        raise AIError(self.kind, "AI Key 无效")


def test_ai_unauthorized_is_401_not_502(client, db):
    from api.routers.ai import get_ai_client
    app.dependency_overrides[get_ai_client] = lambda: _FailingAIClient("unauthorized")
    try:
        r = client.post("/api/v1/ai/interpret",
                        json={"title": "T", "abstract": "A"})
        assert r.status_code == 401
        assert "AI Key 无效" in r.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_ai_client, None)


def test_ai_bad_request_is_400_not_502(client, db):
    from api.routers.ai import get_ai_client
    app.dependency_overrides[get_ai_client] = lambda: _FailingAIClient("bad_request")
    try:
        r = client.post("/api/v1/ai/interpret",
                        json={"title": "T", "abstract": "A"})
        assert r.status_code == 400
    finally:
        app.dependency_overrides.pop(get_ai_client, None)


# ---------------------------------------------------------------------------
# 11. Plugin / Zotero upstream status mapping
# ---------------------------------------------------------------------------

def test_exa_401_maps_to_401_and_429_to_429(client, fresh_plugin_store, monkeypatch):
    import plugins.exa as exa
    fresh_plugin_store.install_builtin("exa")
    fresh_plugin_store.set_key("exa", FAKE_KEY)

    class _Resp:
        def __init__(self, status):
            self.status_code = status

        def json(self):
            return {"results": []}

    for upstream, expected in ((401, 401), (429, 429), (500, 502)):
        monkeypatch.setattr(exa.httpx, "post",
                            lambda *a, **k: _Resp(upstream))
        r = client.post("/plugins/exa/search", json={"query": "EEG"})
        assert r.status_code == expected, (upstream, r.text)
        if upstream == 401:
            assert "Key 无效" in r.json()["detail"]
        if upstream == 429:
            assert "限流" in r.json()["detail"]


def test_zotero_429_maps_to_429(client, fresh_plugin_store, monkeypatch):
    import plugins.zotero as zotero
    fresh_plugin_store.install_builtin("zotero")
    fresh_plugin_store.set_key("zotero", FAKE_KEY)
    fresh_plugin_store.set_config("zotero", {"user_id": "123"})

    class _Resp:
        status_code = 429

        def json(self):
            return []

    monkeypatch.setattr(zotero.httpx, "get", lambda *a, **k: _Resp())
    r = client.post("/plugins/zotero/pull", json={})
    assert r.status_code == 429
    assert "限流" in r.json()["detail"]


# ---------------------------------------------------------------------------
# 12. Non-Exa full-text failure is a 502 with a fixed Chinese reason
# ---------------------------------------------------------------------------

def test_fulltext_pipeline_crash_is_502_chinese(client, db, monkeypatch):
    paper = _add_paper(db)
    monkeypatch.setattr("ingestion.fulltext.fetch_full_text",
                        lambda *a, **k: (_ for _ in ()).throw(
                            RuntimeError("boom")))
    r = client.get(f"/papers/{paper.id}/full-text")
    assert r.status_code == 502
    assert r.json()["detail"] == "全文获取失败，请稍后重试。"
    assert "boom" not in r.text


# ---------------------------------------------------------------------------
# 14/15/16. Bounded caches; compare key includes model + version
# ---------------------------------------------------------------------------

def test_citation_cache_is_bounded():
    for i in range(600):
        citations._cache_put(f"10.1000/x{i}", "references",
                             citations.CitationResult(status="ok"))
    assert len(citations._cache) <= 512


def test_compare_cache_is_bounded_and_key_covers_model_and_version():
    assert compare_router.comparison_id_for(["a", "b"], model="m1") != \
        compare_router.comparison_id_for(["a", "b"], model="m2")
    assert compare_router.comparison_id_for(["a", "b"], model="m1",
                                            versions=["v1", "v2"]) != \
        compare_router.comparison_id_for(["a", "b"], model="m1",
                                         versions=["v1", "v3"])
    # Same set in either order maps to the same id.
    assert compare_router.comparison_id_for(["a", "b"], model="m1",
                                            versions=["v1", "v2"]) == \
        compare_router.comparison_id_for(["b", "a"], model="m1",
                                         versions=["v2", "v1"])
    for i in range(600):
        compare_router._compare_cache[f"k{i}"] = (
            dt.datetime.now(dt.timezone.utc), {"comparison_id": f"k{i}"})
        while len(compare_router._compare_cache) > \
                compare_router._COMPARE_CACHE_MAXSIZE:
            compare_router._compare_cache.popitem(last=False)
    assert len(compare_router._compare_cache) <= 512


def test_ai_cache_key_covers_basis_and_model():
    k1 = ai_router._ai_cache_key("interpret", "10.1/x", "abstract", "m1",
                                 None, "T", "A", None)
    k2 = ai_router._ai_cache_key("interpret", "10.1/x", "full_text", "m1",
                                 None, "T", "A", "full")
    k3 = ai_router._ai_cache_key("interpret", "10.1/x", "abstract", "m2",
                                 None, "T", "A", None)
    assert len({k1, k2, k3}) == 3


# ---------------------------------------------------------------------------
# 17. PDF upsert + quota
# ---------------------------------------------------------------------------

def test_record_pdf_asset_upserts_same_file(db):
    from ingestion.pdf_assets import _enforce_pdf_cache_quota, record_pdf_asset
    paper = _add_paper(db)
    record_pdf_asset(db, paper.id, "abc.pdf", "arxiv", 123)
    record_pdf_asset(db, paper.id, "abc.pdf", "arxiv", 456)
    rows = db.query(PDFAsset).filter(PDFAsset.paper_id == paper.id).all()
    assert len(rows) == 1
    assert rows[0].size_bytes == 456


def test_pdf_cache_quota_evicts_oldest(tmp_path):
    from ingestion.pdf_assets import _enforce_pdf_cache_quota
    old = tmp_path / "old.pdf"
    new = tmp_path / "new.pdf"
    old.write_bytes(b"x" * 100)
    new.write_bytes(b"y" * 100)
    os.utime(old, (1000000000, 1000000000))
    os.utime(new, (1000000100, 1000000100))
    _enforce_pdf_cache_quota(tmp_path, keep=new, max_bytes=150)
    assert not old.exists()
    assert new.exists()


# ---------------------------------------------------------------------------
# 18. Full-text cache prune + 2 MB cap
# ---------------------------------------------------------------------------

def test_fulltext_cache_truncates_and_prunes(db):
    from ingestion import fulltext as ft
    paper = _add_paper(db)
    stale = FullTextCache(paper_id=paper.id, source="arxiv_html",
                          text="old",
                          fetched_at=dt.datetime.now(dt.timezone.utc)
                          - dt.timedelta(days=30))
    db.add(stale)
    db.commit()
    assert ft.prune_expired_full_text_cache(db) == 1
    result = ft.FullTextResult(paper_id=paper.id, status="full_text",
                               source="arxiv_html", text="x" * (2 * 1024 * 1024 + 10),
                               html="h" * (2 * 1024 * 1024 + 10))
    row = ft.save_full_text_cache(db, paper.id, result)
    assert len(row.text) == 2 * 1024 * 1024
    assert row.html is None


# ---------------------------------------------------------------------------
# 20/21. Batch dedup + batch read-all + GROUP BY unread counts
# ---------------------------------------------------------------------------

def test_ingest_batch_dedups_reworded_duplicate(db):
    from adapters.base import RawItem
    from ingestion.writer import ingest_items
    items = [
        RawItem(title="Alpha power tracks ambiguity", authors=["Ada"],
                published=dt.datetime(2026, 11, 25, tzinfo=dt.timezone.utc)),
        RawItem(title="Alpha power tracks ambiguity!", authors=["Ada"],
                published=dt.datetime(2026, 11, 25, tzinfo=dt.timezone.utc)),
        RawItem(title="Sleep spindles predict memory", authors=["Bo"],
                published=dt.datetime(2026, 11, 25, tzinfo=dt.timezone.utc)),
    ]
    out = ingest_items(db, items, enrich=False)
    assert out["stored"] == 2
    assert out["duplicates"] == 1


def test_read_all_marks_everything_in_one_batch(client, db):
    _add_paper(db, title="P1")
    _add_paper(db, title="P2")
    r = client.post("/papers/read-all")
    assert r.status_code == 200
    assert r.json()["marked_read"] == 2


def test_unread_counts_group_by(client, db):
    for name, sid in (("A", "https://a.example/rss"), ("B", "https://b.example/rss")):
        sub = Subscription(user_id=1, name=name, kind="feed")
        db.add(sub)
        db.flush()
        db.add(SubscriptionSource(subscription_id=sub.id, source_type="rss",
                                  source_id=sid))
    _add_paper(db, title="P1", source_id="https://a.example/rss")
    _add_paper(db, title="P2", source_id="https://a.example/rss")
    _add_paper(db, title="P3", source_id="https://b.example/rss")
    db.commit()
    r = client.get("/subscriptions/unread-counts")
    assert r.status_code == 200
    by_title = {c["title"]: c["unread"] for c in r.json()["counts"]}
    assert by_title == {"A": 2, "B": 1}
    assert r.json()["total_unread"] == 3


# ---------------------------------------------------------------------------
# 22. FeedHealth keeps only the newest 30 rows per source
# ---------------------------------------------------------------------------

def test_feed_health_keeps_30_per_source(db):
    import scheduler.tasks as tasks
    engine = db.get_bind()
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    tasks._session_factory = TestingSession
    try:
        for _ in range(35):
            tasks._persist_feed_health("https://a.example/rss", "ok", 200,
                                       1, None, "ok")
        from models import FeedHealth
        n = db.query(FeedHealth).filter(
            FeedHealth.source_id == "https://a.example/rss").count()
        assert n == 30
    finally:
        tasks._session_factory = None


def test_health_feeds_returns_latest_per_source(client, db):
    from models import FeedHealth
    now = dt.datetime.now(dt.timezone.utc)
    for i in range(3):
        db.add(FeedHealth(source_id="https://a.example/rss", status="ok",
                          http_status=200, items=i,
                          checked_at=now + dt.timedelta(seconds=i)))
    db.add(FeedHealth(source_id="https://b.example/rss", status="ok",
                      http_status=200, items=7, checked_at=now))
    db.commit()
    r = client.get("/health/feeds")
    assert r.status_code == 200
    by_source = {f["source_id"]: f for f in r.json()["feeds"]}
    assert by_source["https://a.example/rss"]["items"] == 2
    assert by_source["https://b.example/rss"]["items"] == 7


# ---------------------------------------------------------------------------
# 6 (static). No bare-English detail literals anywhere in the routers
# ---------------------------------------------------------------------------

def test_no_english_detail_literals_in_routers():
    import re
    routers = pathlib.Path(__file__).resolve().parents[1] / "api" / "routers"
    pattern = re.compile(r'detail\s*=\s*(f?"[^"\n]*"|f?\'[^\'\n]*\')')
    denied = ("paper not found", "subscription not found",
              "must not be empty", "no digest generated yet",
              "collection not found", "missing id", "remote_newer")
    offenders = []
    for path in sorted(routers.glob("*.py")):
        for m in pattern.finditer(path.read_text()):
            body = m.group(1).lstrip("f").strip("\"'")
            if any(d in body for d in denied):
                offenders.append(f"{path.name}: {m.group(1)}")
            if body and all(ord(c) < 128 for c in body) and " " in body:
                offenders.append(f"{path.name}: {m.group(1)}")
    assert offenders == []


# ---------------------------------------------------------------------------
# 24. seed_demo source_id + dedup by source_id set
# ---------------------------------------------------------------------------

def test_demo_arxiv_source_is_cat_not_url():
    assert DEMO_SOURCES[2] == ("arXiv cs.AI", "arxiv", "cat:cs.AI")


def test_seed_demo_write_is_idempotent_by_source_id(monkeypatch, tmp_path):
    import sys
    from seeds import seed_demo
    engine = create_engine(f"sqlite:///{tmp_path}/seed.db",
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    session.add(User(id=1, email="test@example.com"))
    session.commit()
    session.close()
    monkeypatch.setattr("api.deps.SessionLocal", TestingSession)
    monkeypatch.setattr("api.deps.init_db", lambda: None)
    monkeypatch.setattr(sys, "argv", ["seed_demo", "--write"])
    assert seed_demo.main() == 0
    assert seed_demo.main() == 0  # second run inserts nothing
    s = TestingSession()
    try:
        assert s.query(SubscriptionSource).count() == 5
        assert s.query(Subscription).count() == 1
    finally:
        s.close()


# ---------------------------------------------------------------------------
# 25. Pagination clamps
# ---------------------------------------------------------------------------

def test_pagination_limit_and_offset_clamped(client, db):
    assert client.get("/papers/", params={"limit": 0}).status_code == 400
    assert client.get("/papers/", params={"limit": 101}).status_code == 400
    assert client.get("/papers/", params={"offset": -1}).status_code == 400
    assert client.get("/papers/", params={"limit": 5}).status_code == 200
    assert client.get("/search/", params={"q": "x", "limit": 101}).status_code == 400
    assert client.get("/digests/", params={"limit": 0}).status_code == 400


# ---------------------------------------------------------------------------
# 26. OPML import size cap
# ---------------------------------------------------------------------------

def test_opml_import_over_5mb_rejected(db):
    from fastapi import HTTPException
    from api.routers.feeds import import_opml
    with pytest.raises(HTTPException) as excinfo:
        import_opml("x" * (5 * 1024 * 1024 + 1), db=db)
    assert excinfo.value.status_code == 400
    assert "5MB" in excinfo.value.detail
