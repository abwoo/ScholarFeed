"""Full-text pipeline + Exa fallback + cache + figures (2026-11-30).

All network is mocked (httpx MockTransport for arXiv / Europe PMC,
monkeypatched httpx.post for Exa). No real Exa/API call, no real key:
the "key" used here is the literal string "test-key-not-real-12345".
"""
import datetime as dt

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import plugins.exa as exa_module
from adapters.rss.parser import parse_feed_bytes
from api.deps import get_db
from api.main import app
from ingestion import fulltext
from ingestion.fulltext import (
    FullTextUnavailable, extract_figures, fetch_full_text, html_to_text,
)
from models import Base, FullTextCache, Paper, User
from plugins.errors import PluginNotConnectedError

FAKE_KEY = "test-key-not-real-12345"

SENTENCE = "Closed-loop EEG neurofeedback reshapes sensorimotor rhythms. "
LONG_BODY = SENTENCE * 30  # > 500 chars of body text

ARXIV_HTML = f"""<html><head><title>Test paper</title></head><body>
<article><h1>Test paper</h1>
<p>{LONG_BODY}</p>
<figure><img src="/figures/fig1.png" alt="alt caption">
<figcaption>Figure 1: Alpha power over motor cortex.</figcaption></figure>
<img src="https://example.org/standalone.png" alt="Standalone diagram">
<table><caption>Table 1: Participant counts.</caption>
<tr><td>20</td></tr></table>
</article></body></html>"""

PMC_XML = f"""<?xml version="1.0"?><article xmlns:xlink="http://www.w3.org/1999/xlink">
<body><sec><title>Introduction</title><p>{LONG_BODY}</p>
<p>Second paragraph of the open-access body.</p></sec></body></article>"""

PMC_SEARCH_OPEN = {"resultList": {"result": [
    {"pmcid": "PMC1234567", "isOpenAccess": "Y", "title": "Open paper"}]}}
PMC_SEARCH_CLOSED = {"resultList": {"result": [
    {"pmcid": "PMC7654321", "isOpenAccess": "N", "title": "Closed paper"}]}}
PMC_SEARCH_NONE = {"resultList": {"result": []}}


def _mock_client(handler, **kwargs):
    return httpx.Client(transport=httpx.MockTransport(handler), **kwargs)


def _handler(calls):
    """Route mocked requests: arXiv HTML, Europe PMC search + fullTextXML."""
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if "export.arxiv.org/html/2301.00001" in url:
            return httpx.Response(200, text=ARXIV_HTML,
                                  headers={"content-type": "text/html"})
        if "export.arxiv.org/html/" in url:
            return httpx.Response(404, text="not found")
        if "europepmc/webservices/rest/search" in url:
            if "10.1000%2Fopen" in url or "10.1000/open" in url:
                return httpx.Response(200, json=PMC_SEARCH_OPEN)
            if "10.1000%2Fclosed" in url or "10.1000/closed" in url:
                return httpx.Response(200, json=PMC_SEARCH_CLOSED)
            return httpx.Response(200, json=PMC_SEARCH_NONE)
        if "europepmc/webservices/rest/PMC1234567/fullTextXML" in url:
            return httpx.Response(200, content=PMC_XML.encode(),
                                  headers={"content-type": "application/xml"})
        if "europepmc/webservices/rest/" in url and "fullTextXML" in url:
            return httpx.Response(404, text="not found")
        return httpx.Response(404, text="not found")
    return handler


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
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db):
    with TestClient(app) as c:
        yield c


def _add_paper(db, **kw):
    p = Paper(title=kw.get("title", "Test paper"), **{k: v for k, v in kw.items()
                                                      if k != "title"})
    db.add(p)
    db.commit()
    return p


def _exa_fake_post(text="Exa fetched full text. " * 20):
    def fake_post(url, json=None, headers=None, timeout=None):
        assert url == "https://api.exa.ai/contents"
        assert headers["x-api-key"] == FAKE_KEY
        return _FakeResp(200, {"results": [{"url": json["urls"][0], "text": text}]})
    return fake_post


class _FakeResp:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


# --- 1. Priority: RSS content:encoded beats arXiv HTML ---

def test_rss_content_beats_arxiv_html():
    calls: list[str] = []
    client = _mock_client(_handler(calls))
    paper = {"arxiv_id": "2301.00001", "url": "https://arxiv.org/abs/2301.00001",
             "rss_content": f"<p>{LONG_BODY}</p>"}
    out = fetch_full_text(paper, client=client)
    assert out.status == "full_text" and out.source == "rss_content"
    assert "neurofeedback" in out.text
    assert calls == [], "arXiv HTML must not be fetched when RSS content wins"


def test_rss_parser_keeps_content_encoded():
    rss = (b'<?xml version="1.0"?><rss version="2.0" '
           b'xmlns:content="http://purl.org/rss/1.0/modules/content/">'
           b'<channel><title>T</title><item><title>P</title>'
           b'<link>https://example.org/1</link>'
           b'<content:encoded><![CDATA[<p>' + LONG_BODY.encode() + b'</p>]]></content:encoded>'
           b'</item></channel></rss>')
    kind, items = parse_feed_bytes(rss)
    assert kind == "rss" and len(items) == 1
    assert LONG_BODY.strip() in items[0].extra["content_encoded"]
    # And the pipeline accepts it straight from the parsed RawItem.
    out = fetch_full_text(items[0], client=_mock_client(_handler([])))
    assert out.source == "rss_content" and out.status == "full_text"


# --- 2. arXiv HTML ---

def test_arxiv_html_fetch():
    calls: list[str] = []
    out = fetch_full_text({"arxiv_id": "2301.00001",
                           "url": "https://arxiv.org/abs/2301.00001"},
                          client=_mock_client(_handler(calls)))
    assert out.status == "full_text" and out.source == "arxiv_html"
    assert "neurofeedback" in out.text
    assert out.html is not None and len(out.figures) == 3
    assert any("export.arxiv.org/html/2301.00001" in u for u in calls)


def test_arxiv_html_404_is_a_miss_not_a_crash():
    out = fetch_full_text({"arxiv_id": "9999.99999",
                           "url": "https://arxiv.org/abs/9999.99999"},
                          allow_exa=False,
                          client=_mock_client(_handler([])))
    assert out.status == "abstract_only" and out.text is None
    assert "arXiv" in out.reason


# --- 3. Europe PMC ---

def test_europe_pmc_full_text_via_doi():
    out = fetch_full_text({"doi": "10.1000/open",
                           "url": "https://doi.org/10.1000/open"},
                          allow_exa=False,
                          client=_mock_client(_handler([])))
    assert out.status == "full_text" and out.source == "europe_pmc"
    assert "neurofeedback" in out.text
    assert "Second paragraph" in out.text


def test_europe_pmc_non_open_access_is_skipped():
    out = fetch_full_text({"doi": "10.1000/closed",
                           "url": "https://doi.org/10.1000/closed"},
                          allow_exa=False,
                          client=_mock_client(_handler([])))
    assert out.status == "abstract_only"
    assert "非开放获取" in out.reason


def test_europe_pmc_direct_pmcid_skips_search():
    calls: list[str] = []
    out = fetch_full_text({"pmcid": "PMC1234567",
                           "url": "https://europepmc.org/article/MED/1"},
                          allow_exa=False,
                          client=_mock_client(_handler(calls)))
    assert out.status == "full_text" and out.source == "europe_pmc"
    assert not any("rest/search" in u for u in calls)


# --- 4. Exa fallback: called with only the original URL; no key → error ---

def test_exa_fallback_uses_original_url_only(monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", FAKE_KEY)
    monkeypatch.setattr(exa_module.httpx, "post", _exa_fake_post())
    out = fetch_full_text({"url": "https://example.org/paper",
                           "pdf_url": "https://example.org/paper.pdf"},
                          client=_mock_client(_handler([])))
    assert out.status == "full_text" and out.source == "exa"
    assert "Exa fetched" in out.text


def test_exa_without_key_raises_not_connected(monkeypatch):
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    with pytest.raises(PluginNotConnectedError, match="未连接"):
        fetch_full_text({"url": "https://example.org/paper"},
                        client=_mock_client(_handler([])))


def test_exa_disabled_never_called(monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", FAKE_KEY)

    def boom(*a, **k):
        raise AssertionError("Exa must not be called when allow_exa=False")

    monkeypatch.setattr(exa_module.httpx, "post", boom)
    out = fetch_full_text({"url": "https://example.org/paper"},
                          allow_exa=False, client=_mock_client(_handler([])))
    assert out.status == "abstract_only"
    assert "Exa 兜底已关闭" in out.reason


# --- 5. Paywall / nothing available → abstract_only, never invented text ---

def test_paywall_returns_abstract_only_with_chinese_reason():
    out = fetch_full_text({"doi": "10.1000/nothing",
                           "url": "https://doi.org/10.1000/nothing"},
                          allow_exa=False, client=_mock_client(_handler([])))
    assert out.status == "abstract_only" and out.text is None
    assert "Europe PMC" in out.reason
    assert "仅显示摘要" in out.reason or "未能" in out.reason


def test_pdf_without_extraction_library_falls_through_to_exa(monkeypatch):
    # requirements.txt ships no pypdf/pdfminer: step (d) must record its
    # reason and move on instead of failing or inventing text.
    assert fulltext._pdf_text_library() is None
    monkeypatch.setenv("EXA_API_KEY", FAKE_KEY)
    monkeypatch.setattr(exa_module.httpx, "post", _exa_fake_post())
    out = fetch_full_text({"pdf_url": "https://arxiv.org/pdf/2301.00001",
                           "url": "https://arxiv.org/abs/2301.00001"},
                          client=_mock_client(_handler([])))
    assert out.status == "full_text" and out.source == "exa"


# --- 6. Cache: hit serves without network; stale row refetches ---

def test_cache_hit_does_not_hit_network(db):
    calls: list[str] = []
    client = _mock_client(_handler(calls))
    paper = _add_paper(db, arxiv_id="2301.00001",
                       url="https://arxiv.org/abs/2301.00001")
    first = fetch_full_text(paper, session=db, client=client)
    assert first.status == "full_text" and not first.from_cache
    assert db.query(FullTextCache).count() == 1
    n_calls = len(calls)
    second = fetch_full_text(paper, session=db, client=client)
    assert second.status == "full_text" and second.from_cache
    assert second.text == first.text
    assert len(calls) == n_calls, "second fetch must be served from cache"


def test_stale_cache_row_refetches(db):
    calls: list[str] = []
    client = _mock_client(_handler(calls))
    paper = _add_paper(db, arxiv_id="2301.00001",
                       url="https://arxiv.org/abs/2301.00001")
    db.add(FullTextCache(paper_id=paper.id, source="arxiv_html",
                         text="stale body " * 30, html="<p>stale</p>",
                         figures=[],
                         fetched_at=_now_minus(days=8)))
    db.commit()
    out = fetch_full_text(paper, session=db, client=client)
    assert not out.from_cache and "neurofeedback" in out.text
    assert len(calls) == 1  # the stale row did not count as a hit


def _now_minus(days: int) -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)


def test_abstract_only_is_not_cached(db):
    calls: list[str] = []
    paper = _add_paper(db, doi="10.1000/nothing",
                       url="https://doi.org/10.1000/nothing")
    out = fetch_full_text(paper, session=db, allow_exa=False,
                          client=_mock_client(_handler(calls)))
    assert out.status == "abstract_only"
    assert db.query(FullTextCache).count() == 0


# --- 7. Figures: shared extractor ---

def test_extract_figures_from_arxiv_html():
    figs = extract_figures(ARXIV_HTML, base_url="https://export.arxiv.org/html/2301.00001")
    assert [f["type"] for f in figs] == ["image", "image", "table"]
    assert figs[0]["url"] == "https://export.arxiv.org/figures/fig1.png"
    assert figs[0]["caption"] == "Figure 1: Alpha power over motor cortex."
    assert figs[1]["caption"] == "Standalone diagram"
    assert figs[2]["caption"] == "Table 1: Participant counts."
    assert figs[2]["url"] is None


def test_html_to_text_drops_script_and_style():
    html = ("<html><head><style>.x{color:red}</style></head><body>"
            "<script>var x = 1;</script><p>Real body text.</p></body></html>")
    text = html_to_text(html)
    assert "Real body text." in text
    assert "var x" not in text and "color:red" not in text


# --- 8. API endpoints ---

def test_get_full_text_endpoint_uses_cache_and_v1(client, db, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(fulltext, "_default_client",
                        lambda: _mock_client(_handler(calls)))
    paper = _add_paper(db, arxiv_id="2301.00001",
                       url="https://arxiv.org/abs/2301.00001")
    r = client.get(f"/api/v1/papers/{paper.id}/full-text")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "full_text" and body["source"] == "arxiv_html"
    assert body["from_cache"] is False and body["text_chars"] > 500
    assert body["figures_count"] == 3
    n_calls = len(calls)
    r2 = client.get(f"/papers/{paper.id}/full-text")  # bare route, same cache
    assert r2.status_code == 200 and r2.json()["from_cache"] is True
    assert len(calls) == n_calls


def test_post_fetch_full_text_forces_refetch(client, db, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(fulltext, "_default_client",
                        lambda: _mock_client(_handler(calls)))
    paper = _add_paper(db, arxiv_id="2301.00001",
                       url="https://arxiv.org/abs/2301.00001")
    assert client.get(f"/papers/{paper.id}/full-text").status_code == 200
    n_calls = len(calls)
    r = client.post(f"/papers/{paper.id}/fetch-full-text", json={"allow_exa": True})
    assert r.status_code == 200
    assert r.json()["from_cache"] is False
    assert len(calls) > n_calls, "POST must ignore the cache and refetch"


def test_post_fetch_full_text_exa_not_connected_is_502(client, db, monkeypatch):
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    monkeypatch.setattr(fulltext, "_default_client",
                        lambda: _mock_client(_handler([])))
    paper = _add_paper(db, url="https://example.org/paper")
    r = client.post(f"/papers/{paper.id}/fetch-full-text", json={"allow_exa": True})
    assert r.status_code == 502
    assert "未连接" in r.json()["detail"]
    assert "插件" in r.json()["detail"] and "Exa" in r.json()["detail"]


def test_get_full_text_abstract_only_when_nothing_available(client, db, monkeypatch):
    monkeypatch.setattr(fulltext, "_default_client",
                        lambda: _mock_client(_handler([])))
    paper = _add_paper(db, doi="10.1000/nothing",
                       url="https://doi.org/10.1000/nothing")
    r = client.post(f"/papers/{paper.id}/fetch-full-text",
                    json={"allow_exa": False})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "abstract_only" and body["text"] is None
    assert body["reason"]


def test_get_figures_endpoint_from_cached_arxiv_html(client, db, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(fulltext, "_default_client",
                        lambda: _mock_client(_handler(calls)))
    paper = _add_paper(db, arxiv_id="2301.00001",
                       url="https://arxiv.org/abs/2301.00001")
    r = client.get(f"/api/v1/papers/{paper.id}/figures")
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "arxiv_html"
    assert len(body["figures"]) == 3
    assert body["figures"][0]["url"] == "https://export.arxiv.org/figures/fig1.png"
    assert body["note"] == ""


def test_get_figures_without_html_returns_empty_with_note(client, db, monkeypatch):
    monkeypatch.setattr(fulltext, "_default_client",
                        lambda: _mock_client(_handler([])))
    paper = _add_paper(db, doi="10.1000/nothing",
                       url="https://doi.org/10.1000/nothing")
    r = client.get(f"/papers/{paper.id}/figures")
    assert r.status_code == 200
    body = r.json()
    assert body["figures"] == []
    assert "PDF" in body["note"] and "HTML" in body["note"]


def test_full_text_unknown_paper_is_404(client, db):
    assert client.get("/papers/999999/full-text").status_code == 404
    assert client.post("/papers/999999/fetch-full-text",
                       json={}).status_code == 404
    assert client.get("/papers/999999/figures").status_code == 404


def test_full_text_by_doi_with_slash(client, db, monkeypatch):
    monkeypatch.setattr(fulltext, "_default_client",
                        lambda: _mock_client(_handler([])))
    paper = _add_paper(db, doi="10.1000/open",
                       url="https://doi.org/10.1000/open")
    r = client.get("/papers/10.1000/open/full-text")
    assert r.status_code == 200
    assert r.json()["source"] == "europe_pmc"
