"""Wiring-gaps regression tests (2026-11-30 backend wiring pass).

Covers, one section per item:
  1. ReadingState wiring: mark read/unread, read-all, read_status filter,
     GET /subscriptions/unread-counts.
  2. Per-subscription papers: GET /papers?subscription_id=... (the chosen
     surface — no separate GET /feeds/{id}/items endpoint); Paper.source_id
     stamped at ingest; FeedItem model deleted (no dead table left).
  3. Subscription fields persisted: websiteURL / updateFrequency /
     lastCheckedAt; OPML import keeps htmlUrl, export writes it back.
  4. PATCH /subscriptions/{id}; POST /subscriptions/ with feedURL also
     creates the SubscriptionSource row.
  5. Feed-health beat entry (6 h) + POST /health/feeds/check.
  6. Title-similarity dedup wired into store_paper: reworded duplicates
     collapse, preprint/published pairs link via PaperVersion (never merge).
  7. Daily digest: window with no new papers yields an explicitly empty
     digest — old papers are NOT pulled in to fill it.
  8. digests.py docstring no longer claims the digest task is unwired;
     poll_tier1 passes SCHOLARFEED_CONTACT_EMAIL (or empty) as mailto.

SQLite + TestClient only; the only network is a loopback HTTP server.
"""
import datetime as dt
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import enrichment.enrich as enrich_mod
import scheduler.tasks as tasks
from adapters.base import RawItem
from api.deps import get_db
from api.main import app
from api.routers.subscriptions import subscription_uuid
from ingestion.writer import ingest_items
from models import (
    Base, Digest, FeedHealth, Paper, PaperAuthor, PaperVersion,
    ReadingState, SourceType, Subscription, SubscriptionSource, User,
)

RSS_BODY = (b'<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>'
            b'<item><title>Fresh paper</title><link>https://example.org/1</link>'
            b'<pubDate>Mon, 24 Nov 2026 10:00:00 GMT</pubDate></item>'
            b'</channel></rss>')


def _fresh_rss_body() -> bytes:
    """Same feed, but with a just-now pubDate: the RSS adapter drops
    items older than the poll's `since` (1 day), so a fixed old date
    would make poll_tier1 fetch 0 items."""
    from email.utils import format_datetime
    pub = format_datetime(dt.datetime.now(dt.timezone.utc))
    return (b'<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>'
            b'<item><title>Fresh paper</title><link>https://example.org/1</link>'
            b'<pubDate>' + pub.encode() + b'</pubDate></item>'
            b'</channel></rss>')


class _RSSHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = _fresh_rss_body()
        self.send_response(200)
        self.send_header("Content-Type", "application/rss+xml")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def _server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _RSSHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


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
    tasks._session_factory = TestingSession
    try:
        yield session
    finally:
        app.dependency_overrides.pop(get_db, None)
        tasks._session_factory = None
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db):
    with TestClient(app) as c:
        yield c


def _add_subscription(db, name, url, category=None, website_url=None):
    sub = Subscription(user_id=1, name=name, kind="feed", website_url=website_url)
    db.add(sub)
    db.flush()
    db.add(SubscriptionSource(subscription_id=sub.id, source_type=SourceType.RSS,
                              source_id=url, category=category))
    db.commit()
    return sub


def _add_paper(db, title, source_id=None, doi=None, arxiv_id=None,
               days_ago=0, authors=None):
    p = Paper(title=title, source_id=source_id, doi=doi, arxiv_id=arxiv_id,
              published_date=dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_ago))
    db.add(p)
    db.flush()
    for i, name in enumerate(authors or []):
        db.add(PaperAuthor(paper_id=p.id, name=name, position=i))
    db.commit()
    return p


# --- 1. ReadingState wiring ----------------------------------------------

def test_mark_read_unread_and_read_status_filter(client, db):
    p1 = _add_paper(db, "Paper one")
    p2 = _add_paper(db, "Paper two")
    # Nothing is pre-marked read: both show unread, read flag False.
    assert {p["read"] for p in client.get("/papers/").json()} == {False}
    r = client.post(f"/papers/{p1.id}/read")
    assert r.status_code == 200 and r.json()["read"] is True
    assert r.json()["db_id"] == p1.id
    assert [p["title"] for p in client.get("/papers/", params={"read_status": "read"}).json()] == ["Paper one"]
    assert [p["title"] for p in client.get("/papers/", params={"read_status": "unread"}).json()] == ["Paper two"]
    # Single-paper view carries the same flag.
    assert client.get(f"/papers/{p1.id}").json()["read"] is True
    assert client.get(f"/papers/{p2.id}").json()["read"] is False
    # Un-marking returns it to the unread list.
    assert client.post(f"/papers/{p1.id}/unread").json()["read"] is False
    assert len(client.get("/papers/", params={"read_status": "unread"}).json()) == 2
    # Unknown paper 404s; bad filter value 400s.
    assert client.post("/papers/99999/read").status_code == 404
    assert client.get("/papers/", params={"read_status": "bogus"}).status_code == 400
    # Read state is keyed by paper, not by DOI string: DOI form resolves too.
    p3 = _add_paper(db, "Paper three", doi="10.1234/test.5678")
    assert client.post("/papers/10.1234/test.5678/read").status_code == 200
    assert db.query(ReadingState).filter(ReadingState.paper_id == p3.id).one().read is True


def test_mark_all_read_and_unread_counts(client, db):
    sub_a = _add_subscription(db, "A", "https://a.example/feed.xml")
    sub_b = _add_subscription(db, "B", "https://b.example/feed.xml")
    _add_paper(db, "A paper 1", source_id="https://a.example/feed.xml")
    _add_paper(db, "A paper 2", source_id="https://a.example/feed.xml")
    _add_paper(db, "B paper 1", source_id="https://b.example/feed.xml")
    _add_paper(db, "Orphan paper")  # no source_id: no subscription, total only
    body = client.get("/subscriptions/unread-counts").json()
    assert body["total_unread"] == 4
    by_title = {c["title"]: c["unread"] for c in body["counts"]}
    assert by_title == {"A": 2, "B": 1}
    # Subscription list carries the same unreadCount.
    listed = {s["title"]: s["unreadCount"] for s in client.get("/subscriptions/").json()}
    assert listed == {"A": 2, "B": 1}
    # Read-all scoped to A leaves B + orphan unread.
    r = client.post("/papers/read-all", params={"subscription_id": str(sub_a.id)})
    assert r.status_code == 200 and r.json()["marked_read"] == 2
    body = client.get("/subscriptions/unread-counts").json()
    assert body["total_unread"] == 2
    assert {c["title"]: c["unread"] for c in body["counts"]} == {"A": 0, "B": 1}
    # Unscoped read-all finishes the rest; second run marks 0 (idempotent).
    assert client.post("/papers/read-all").json()["marked_read"] == 2
    assert client.post("/papers/read-all").json()["marked_read"] == 0
    assert client.get("/subscriptions/unread-counts").json()["total_unread"] == 0
    # Unknown subscription 404s on scoped read-all.
    assert client.post("/papers/read-all", params={"subscription_id": "99999"}).status_code == 404
    _ = sub_b


# --- 2. Per-subscription papers + Paper.source_id + FeedItem deleted -----

def test_papers_by_subscription_id_forms(client, db):
    sub = _add_subscription(db, "A", "https://a.example/feed.xml")
    _add_subscription(db, "B", "https://b.example/feed.xml")
    _add_paper(db, "A paper", source_id="https://a.example/feed.xml")
    _add_paper(db, "B paper", source_id="https://b.example/feed.xml")
    _add_paper(db, "Orphan paper")
    # Integer db_id, stable UUID, and raw feed URL all resolve to A's papers.
    for ident in (str(sub.id), subscription_uuid(sub.id), "https://a.example/feed.xml"):
        r = client.get("/papers/", params={"subscription_id": ident})
        assert r.status_code == 200
        assert [p["title"] for p in r.json()] == ["A paper"]
    # Unknown subscription 404s; a raw URL matching nothing returns [].
    assert client.get("/papers/", params={"subscription_id": "99999"}).status_code == 404
    assert client.get("/papers/", params={"subscription_id": "https://nope.example/x.xml"}).json() == []
    # Read filter composes with the subscription filter.
    p = db.query(Paper).filter(Paper.title == "A paper").one()
    client.post(f"/papers/{p.id}/read")
    assert client.get("/papers/", params={"subscription_id": str(sub.id),
                                          "read_status": "unread"}).json() == []


def test_ingest_stamps_source_id(client, db, monkeypatch):
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", lambda doi, mailto="": {})
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", lambda doi: {})
    counts = ingest_items(db, [RawItem(title="Stamped paper", doi="10.1038/stamp-1")],
                          source_id="https://a.example/feed.xml")
    assert counts["stored"] == 1
    paper = db.query(Paper).one()
    assert paper.source_id == "https://a.example/feed.xml"
    # And the paper shows up under its subscription's listing.
    _add_subscription(db, "A", "https://a.example/feed.xml")
    r = client.get("/papers/", params={"subscription_id": "https://a.example/feed.xml"})
    assert [p["title"] for p in r.json()] == ["Stamped paper"]


def test_poll_sources_tags_items_with_source_id(monkeypatch, db):
    from ingestion.scheduler import poll_sources
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", lambda doi, mailto="": {})
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", lambda doi: {})

    class _Stub:
        def __init__(self, *a, **k):
            pass

        def fetch(self, since=None, **kw):
            return [RawItem(title="Polled paper", doi="10.1038/poll-1")]

    monkeypatch.setattr("ingestion.scheduler.get_adapter", lambda *a, **k: _Stub())
    report = poll_sources([{"source_type": "rss", "source_id": "https://x.example/f.xml"}],
                          db=db)
    assert report["ingest"]["stored"] == 1
    assert db.query(Paper).one().source_id == "https://x.example/f.xml"


def test_feed_item_model_is_deleted():
    import models
    assert not hasattr(models, "FeedItem")
    assert "feed_items" not in Base.metadata.tables


# --- 3. Subscription fields persisted -------------------------------------

def test_create_with_feed_url_also_creates_source(client, db):
    r = client.post("/subscriptions/", params={
        "name": "Nature", "feedURL": "https://www.nature.com/nature.rss",
        "websiteURL": "https://www.nature.com", "updateFrequency": "weekly"})
    assert r.status_code == 200
    body = r.json()
    assert body["feedURL"] == "https://www.nature.com/nature.rss"
    assert body["websiteURL"] == "https://www.nature.com"
    assert body["updateFrequency"] == "weekly"
    assert body["lastCheckedAt"] is None and body["unreadCount"] == 0
    # The source row exists, so the subscription is listed as a feed.
    feeds = client.get("/feeds/").json()["feeds"]
    assert len(feeds) == 1 and feeds[0]["source_id"] == "https://www.nature.com/nature.rss"
    # Without feedURL, no source row is created (keyword-style subscription).
    r2 = client.post("/subscriptions/", params={"name": "Keyword sub", "kind": "keyword"})
    assert r2.json()["feedURL"] is None and r2.json()["updateFrequency"] == "daily"
    assert db.query(SubscriptionSource).count() == 1


def test_patch_subscription(client, db):
    sub = _add_subscription(db, "Old name", "https://a.example/feed.xml", category="EEG")
    url_id = subscription_uuid(sub.id)
    r = client.patch(f"/subscriptions/{url_id}", json={
        "name": "New name", "category": "AI", "websiteURL": "https://a.example/",
        "updateFrequency": "hourly", "enabled": False})
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "New name" and body["category"] == "AI"
    assert body["websiteURL"] == "https://a.example/"
    assert body["updateFrequency"] == "hourly" and body["enabled"] is False
    # Category lives on the source rows: all of them were re-categorised.
    assert {s.category for s in db.query(SubscriptionSource).all()} == {"AI"}
    assert client.get("/feeds/").json()["feeds"][0]["category"] == "AI"
    # Partial patch leaves the rest untouched; unknown id 404s; bad frequency 400s.
    r2 = client.patch(f"/subscriptions/{sub.id}", json={"enabled": True})
    assert r2.json()["enabled"] is True and r2.json()["title"] == "New name"
    assert client.patch("/subscriptions/99999", json={"name": "x"}).status_code == 404
    assert client.patch(f"/subscriptions/{sub.id}",
                        json={"updateFrequency": "fortnightly"}).status_code == 400


def test_opml_import_keeps_html_url_and_export_writes_it_back(client, db):
    opml = """<?xml version="1.0"?><opml version="2.0"><head><title>t</title></head><body>
<outline text="Journals" title="Journals"><outline type="rss" text="A" xmlUrl="https://a.example/feed.xml" htmlUrl="https://a.example/"/></outline>
</body></opml>"""
    r = client.post("/feeds/opml/import", params={"opml_text": opml})
    assert r.status_code == 200 and r.json()["imported"] == 1
    sub = client.get("/subscriptions/").json()[0]
    assert sub["websiteURL"] == "https://a.example/"
    exported = client.get("/feeds/opml/export").json()["opml"]
    assert 'htmlUrl="https://a.example/"' in exported


def test_poll_tier1_updates_last_checked_at(client, db, monkeypatch):
    srv = _server()
    try:
        _add_subscription(db, "A", f"http://127.0.0.1:{srv.server_port}/feed.xml")
        monkeypatch.setattr(enrich_mod, "enrich_by_doi", lambda doi, mailto="": {})
        monkeypatch.setattr(enrich_mod, "enrich_via_openalex", lambda doi: {})
        result = tasks.poll_tier1.run(user_id=1)
    finally:
        srv.shutdown()
        srv.server_close()
    assert result["sources"] and result["sources"][0].get("new", 0) == 1
    sub = client.get("/subscriptions/").json()[0]
    assert sub["lastCheckedAt"] is not None


# --- 5. Feed-health beat + manual trigger ----------------------------------

def test_feed_health_beat_schedule():
    from scheduler.celery_app import celery_app
    beat = celery_app.conf.beat_schedule
    assert beat["daily-digest-0830"]["task"] == "scheduler.tasks.generate_daily_digest"
    assert beat["poll-tier1-hourly"]["task"] == "scheduler.tasks.poll_tier1"
    entry = beat["feed-health-6h"]
    assert entry["task"] == "scheduler.tasks.check_all_feed_health"
    assert entry["schedule"] == 21600.0


def test_manual_feed_health_check(client, db):
    srv = _server()
    try:
        _add_subscription(db, "A", f"http://127.0.0.1:{srv.server_port}/feed.xml")
        r = client.post("/health/feeds/check")
    finally:
        srv.shutdown()
        srv.server_close()
    assert r.status_code == 200
    body = r.json()
    assert body["checked"] == 1
    assert body["results"][0]["ok"] is True and body["results"][0]["status"] == "ok"
    assert body["results"][0]["persisted"] is True
    assert len(db.query(FeedHealth).all()) == 1
    assert len(client.get("/health/feeds").json()["feeds"]) == 1


def test_manual_feed_health_check_empty_library(client, db):
    r = client.post("/health/feeds/check")
    assert r.status_code == 200
    assert r.json()["checked"] == 0 and r.json()["results"] == []


# --- 6. Title-similarity dedup wired into the writer ----------------------

def test_title_similarity_dedup_collapses_rewording_at_ingest(db, monkeypatch):
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", lambda doi, mailto="": {})
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", lambda doi: {})
    authors = ["Jane Doe", "John Smith"]
    first = ingest_items(db, [RawItem(
        title="EEG decoding with deep neural networks for motor imagery",
        authors=authors, published=dt.datetime(2026, 5, 1, tzinfo=dt.timezone.utc))])
    assert first["stored"] == 1
    second = ingest_items(db, [RawItem(
        title="Deep neural networks for EEG decoding in motor imagery",
        authors=authors, published=dt.datetime(2026, 5, 1, tzinfo=dt.timezone.utc))])
    assert second["stored"] == 0 and second["duplicates"] == 1
    assert db.query(Paper).count() == 1


def test_preprint_published_pair_links_but_never_merges(db, monkeypatch):
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", lambda doi, mailto="": {})
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", lambda doi: {})
    authors = ["Jane Doe", "John Smith"]
    when = dt.datetime(2026, 5, 1, tzinfo=dt.timezone.utc)
    assert ingest_items(db, [RawItem(
        title="EEG decoding with deep neural networks for motor imagery",
        authors=authors, arxiv_id="2601.00001", published=when)])["stored"] == 1
    # Same work, published version (DOI only, near-identical title, same
    # year, shared authors): must be stored as a SECOND row, linked.
    assert ingest_items(db, [RawItem(
        title="EEG decoding with deep neural networks for motor imagery",
        authors=authors, doi="10.1038/s41593-9999", published=when)])["stored"] == 1
    assert db.query(Paper).count() == 2
    assert db.query(PaperVersion).count() == 2
    kinds = {(v.paper_id, v.version_kind) for v in db.query(PaperVersion).all()}
    preprint = db.query(Paper).filter(Paper.arxiv_id == "2601.00001").one()
    published = db.query(Paper).filter(Paper.doi == "10.1038/s41593-9999").one()
    assert (preprint.id, "published") in kinds
    assert (published.id, "preprint") in kinds


def test_distinct_dois_never_merge_at_ingest(db, monkeypatch):
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", lambda doi, mailto="": {})
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", lambda doi: {})
    authors = ["Jane Doe", "John Smith"]
    when = dt.datetime(2026, 5, 1, tzinfo=dt.timezone.utc)
    ingest_items(db, [RawItem(title="EEG decoding with deep neural networks for motor imagery",
                              authors=authors, doi="10.1000/aaa", published=when)])
    second = ingest_items(db, [RawItem(title="Deep neural networks for EEG decoding in motor imagery",
                                       authors=authors, doi="10.1000/bbb", published=when)])
    assert second["stored"] == 1 and second["duplicates"] == 0
    assert db.query(Paper).count() == 2
    assert db.query(PaperVersion).count() == 0


# --- 7. Digest: no window fallback -----------------------------------------

def test_digest_window_empty_never_backfills_old_papers(client, db):
    _add_paper(db, "Ancient EEG paper", days_ago=10)
    result = tasks.generate_daily_digest.run(user_id=1)
    assert result["persisted"] is True
    assert result["paper_count"] == 0
    assert result["digest"]["paper_ids"] == []
    row = db.query(Digest).one()
    assert "今日暂无新论文" in row.body_markdown
    assert "Ancient EEG paper" not in row.body_markdown


# --- 8. Docstring + mailto ---------------------------------------------------

def test_digests_docstring_no_longer_claims_unwired():
    import api.routers.digests as digests_mod
    assert "still unwired" not in (digests_mod.__doc__ or "")
    assert "generate_daily_digest" in (digests_mod.__doc__ or "")


def test_poll_tier1_passes_contact_email_as_mailto(db, monkeypatch):
    from api.config import settings
    seen: dict = {}

    def _capture(doi, mailto=""):
        seen["mailto"] = mailto
        return {}

    monkeypatch.setattr(enrich_mod, "enrich_by_doi", _capture)
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", lambda doi: {})
    monkeypatch.setattr(settings, "scholarfeed_contact_email", "deployer@example.com")

    class _Stub:
        def __init__(self, *a, **k):
            pass

        def fetch(self, since=None, **kw):
            return [RawItem(title="Needs enrich", doi="10.1038/enrich-1")]

    monkeypatch.setattr("ingestion.scheduler.get_adapter", lambda *a, **k: _Stub())
    _add_subscription(db, "A", "https://a.example/feed.xml")
    tasks.poll_tier1.run(user_id=1)
    assert seen.get("mailto") == "deployer@example.com"


def test_poll_tier1_mailto_empty_when_no_contact_configured(db, monkeypatch):
    from api.config import settings
    seen: dict = {}

    def _capture(doi, mailto=""):
        seen["mailto"] = mailto
        return {}

    monkeypatch.setattr(enrich_mod, "enrich_by_doi", _capture)
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", lambda doi: {})
    monkeypatch.setattr(settings, "scholarfeed_contact_email", "")
    monkeypatch.setattr(settings, "crossref_mailto", "")

    class _Stub:
        def __init__(self, *a, **k):
            pass

        def fetch(self, since=None, **kw):
            return [RawItem(title="Needs enrich", doi="10.1038/enrich-2")]

    monkeypatch.setattr("ingestion.scheduler.get_adapter", lambda *a, **k: _Stub())
    _add_subscription(db, "A", "https://a.example/feed.xml")
    tasks.poll_tier1.run(user_id=1)
    assert seen.get("mailto") == ""
