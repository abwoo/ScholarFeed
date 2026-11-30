"""Citation chain: references + cited-by (2026-11-30, second-tier, A group).

Covers, with ALL network mocked (httpx.MockTransport) — no test ever
hits Crossref or OpenAlex for real:

- ingestion: Crossref references parse (title/authors/year/DOI kept,
  unstructured-only entries never invented into fields); OpenAlex
  referenced_works batch resolve; OpenAlex cited_by via
  cited_by_api_url; DOI missing -> "not_verified" (未核实);
  OpenAlex 429 -> exponential back-off (2s, 4s, ...) then success,
  and persistent 429 -> "source_unavailable" with a Chinese reason
  and total wait capped at 60 s; successful fetches are cached
  (second call serves from_cache without touching the network);
- router (a throwaway FastAPI app mounting only the citations
  router, so the global app — whose registration is the upper
  layer's job — is never mutated here): unknown paper -> 404,
  DOI-less paper -> not_verified, mocked upstream -> ok payload.

The router tests seed papers through the real ``models.Paper`` ORM
model on an in-memory SQLite database, like test_ai_fulltext_qa.py.
"""
import datetime as dt
import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.deps import get_db
from api.routers import citations as citations_router
from ingestion import citations
from models import Base, Paper, User

DOI = "10.1000/alpha"
OPENALEX_ID = "https://openalex.org/W123456"

CROSSREF_OK = {
    "message": {
        "reference": [
            {"DOI": "10.1000/ref-one", "article-title": "Ref One",
             "author": [{"given": "Ada", "family": "Lovelace"}],
             "year": 2020},
            {"DOI": "10.1000/ref-two", "article-title": "Ref Two",
             "author": [{"family": "Turing"}], "year": 1936},
            # Unstructured-only: no title/DOI is invented from it.
            {"unstructured": "Some proceedings paper, 1999, pp. 1-9."},
        ]
    }
}

OPENALEX_WORK = {
    "id": OPENALEX_ID,
    "title": "Alpha power tracks perceptual ambiguity",
    "doi": f"https://doi.org/{DOI}",
    "publication_year": 2024,
    "authorships": [{"author": {"display_name": "An Author"}}],
    "referenced_works": ["https://openalex.org/W111", "https://openalex.org/W222"],
    "cited_by_api_url": "https://api.openalex.org/works?filter=cites:W123456",
}

OPENALEX_RESOLVED = {
    "results": [
        {"id": "https://openalex.org/W111", "title": "Earlier Work One",
         "doi": "https://doi.org/10.1000/earlier-one", "publication_year": 2019,
         "authorships": [{"author": {"display_name": "First Author"}}]},
        {"id": "https://openalex.org/W222", "title": "Earlier Work Two",
         "doi": None, "publication_year": 2021, "authorships": []},
    ]
}

OPENALEX_CITED_BY = {
    "results": [
        {"id": "https://openalex.org/W999", "title": "Later Work Cites Alpha",
         "doi": "https://doi.org/10.1000/later", "publication_year": 2025,
         "authorships": [{"author": {"display_name": "Later Author"}}]},
    ]
}


def _json_response(payload, status=200):
    return httpx.Response(status, content=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"})


@pytest.fixture(autouse=True)
def _clear_citation_cache():
    citations.clear_cache()
    yield
    citations.clear_cache()


# --- ingestion: Crossref references --------------------------------------

def test_references_from_crossref():
    def handler(request: httpx.Request) -> httpx.Response:
        assert "api.crossref.org" in str(request.url)
        return _json_response(CROSSREF_OK)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = citations.fetch_references(doi=DOI, client=client, sleep_fn=lambda s: None)
    assert result.status == "ok"
    assert result.source == "crossref"
    assert [c.doi for c in result.items] == [
        "10.1000/ref-one", "10.1000/ref-two", None]
    assert result.items[0].title == "Ref One"
    assert result.items[0].authors == ["Ada Lovelace"]
    assert result.items[0].year == 2020
    assert result.items[1].authors == ["Turing"]
    assert result.items[1].year == 1936
    # The unstructured-only entry keeps no invented title/DOI/year.
    assert result.items[2].title is None
    assert result.items[2].doi is None
    assert result.items[2].year is None
    assert result.items[0].url == "https://doi.org/10.1000/ref-one"


def test_references_fall_back_to_openalex_when_crossref_empty():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.crossref.org" in url:
            return _json_response({"message": {"reference": []}})
        if "filter=openalex" in url:
            return _json_response(OPENALEX_RESOLVED)
        if "api.openalex.org/works" in url:
            return _json_response(OPENALEX_WORK)
        raise AssertionError(f"unexpected URL {url}")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = citations.fetch_references(doi=DOI, client=client, sleep_fn=lambda s: None)
    assert result.status == "ok"
    assert result.source == "openalex"
    assert [c.title for c in result.items] == ["Earlier Work One", "Earlier Work Two"]
    assert result.items[0].doi == "10.1000/earlier-one"
    assert result.items[0].authors == ["First Author"]
    assert result.items[1].doi is None  # not invented


def test_references_no_identifier_is_not_verified():
    result = citations.fetch_references(doi=None, openalex_id=None,
                                        sleep_fn=lambda s: None)
    assert result.status == "not_verified"
    assert result.items == []
    assert "没有 DOI" in result.reason
    assert "未核实" in result.reason


# --- ingestion: cited-by ---------------------------------------------------

def test_cited_by_from_openalex():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "filter=cites" in url:
            return _json_response(OPENALEX_CITED_BY)
        if "api.openalex.org/works" in url:
            return _json_response(OPENALEX_WORK)
        raise AssertionError(f"unexpected URL {url}")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = citations.fetch_cited_by(doi=DOI, client=client, sleep_fn=lambda s: None)
    assert result.status == "ok"
    assert result.source == "openalex"
    assert len(result.items) == 1
    assert result.items[0].title == "Later Work Cites Alpha"
    assert result.items[0].doi == "10.1000/later"
    assert result.items[0].year == 2025
    assert result.items[0].authors == ["Later Author"]


def test_cited_by_no_identifier_is_not_verified():
    result = citations.fetch_cited_by(doi=None, sleep_fn=lambda s: None)
    assert result.status == "not_verified"
    assert "未核实" in result.reason


# --- ingestion: 429 back-off ----------------------------------------------

def test_openalex_429_backoff_then_success():
    calls = {"n": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] <= 2:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return _json_response(CROSSREF_OK)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = citations.fetch_references(doi=DOI, client=client,
                                        sleep_fn=sleeps.append)
    assert result.status == "ok"
    assert calls["n"] == 3
    # Retry-After wins: 2 s before each retry.
    assert sleeps == [2.0, 2.0]


def test_crossref_429_backoff_is_exponential_without_retry_after():
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = citations.fetch_references(doi=DOI, client=client,
                                        sleep_fn=sleeps.append)
    assert result.status == "source_unavailable"
    assert result.items == []
    assert "429" in result.reason
    assert "限流" in result.reason
    # 2, 4, 8, 16 — the 32 s step would push the total past the 60 s
    # cap, so it is never slept.
    assert sleeps == [2.0, 4.0, 8.0, 16.0]
    assert sum(sleeps) <= 60.0


def test_openalex_429_failure_says_so_in_chinese():
    def handler(request: httpx.Request) -> httpx.Response:
        if "api.crossref.org" in str(request.url):
            return _json_response({"message": {"reference": []}})
        return httpx.Response(429)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = citations.fetch_references(doi=DOI, client=client,
                                        sleep_fn=lambda s: None)
    assert result.status == "source_unavailable"
    assert "OpenAlex" in result.reason
    assert "未编造" in result.reason


def test_failed_fetch_is_not_cached():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    citations.fetch_references(doi=DOI, client=client, sleep_fn=lambda s: None)
    citations.fetch_references(doi=DOI, client=client, sleep_fn=lambda s: None)
    # 5 attempts per call x 2 calls: failures are never cached.
    assert calls["n"] == 10


def test_successful_fetch_is_cached():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _json_response(CROSSREF_OK)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    first = citations.fetch_references(doi=DOI, client=client, sleep_fn=lambda s: None)
    second = citations.fetch_references(doi=DOI, client=client, sleep_fn=lambda s: None)
    assert first.status == "ok"
    assert second.status == "ok"
    assert second.from_cache is True
    assert calls["n"] == 1  # second call never touched the network


# --- router ----------------------------------------------------------------

@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    session.add(User(id=1, email="test@example.com"))
    session.commit()
    yield session
    session.close()
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def router_client(db, monkeypatch):
    """Throwaway app mounting ONLY the citations router (the global
    app's registration is the upper layer's job — never mutated here).
    The ingestion fetchers are monkeypatched so no network is used."""
    app = FastAPI()
    # citations BEFORE papers, same as the real registration must be.
    app.include_router(citations_router.router, prefix="/papers")

    def _override_get_db():
        s = sessionmaker(bind=db.get_bind(), autoflush=False,
                         autocommit=False)()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_get_db

    def fake_references(*, doi, openalex_id=None, **kwargs):
        return citations.CitationResult(
            status="ok", source="crossref",
            items=[citations.Citation(title="Ref One", authors=["Ada Lovelace"],
                                      year=2020, doi="10.1000/ref-one",
                                      url="https://doi.org/10.1000/ref-one",
                                      source="crossref")])

    def fake_cited_by(*, doi, openalex_id=None, **kwargs):
        if doi is None and openalex_id is None:
            return citations.CitationResult(
                status="not_verified", items=[],
                reason=citations.NO_IDENTIFIER_REASON)
        return citations.CitationResult(
            status="ok", source="openalex",
            items=[citations.Citation(title="Later Work", authors=[],
                                      year=2025, doi="10.1000/later",
                                      url="https://doi.org/10.1000/later",
                                      source="openalex")])

    monkeypatch.setattr(citations_router.citations, "fetch_references",
                        fake_references)
    monkeypatch.setattr(citations_router.citations, "fetch_cited_by",
                        fake_cited_by)
    with TestClient(app) as c:
        yield c


def _add_paper(db, doi=None, title="Alpha power tracks perceptual ambiguity"):
    paper = Paper(title=title, abstract="Some abstract.", doi=doi,
                  published_date=dt.datetime.now(dt.timezone.utc))
    db.add(paper)
    db.commit()
    return paper


def test_router_references_ok(router_client, db):
    paper = _add_paper(db, doi=DOI)
    resp = router_client.get(f"/papers/{DOI}/references")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["source"] == "crossref"
    assert body["count"] == 1
    item = body["items"][0]
    assert item["title"] == "Ref One"
    assert item["authors"] == ["Ada Lovelace"]
    assert item["year"] == 2020
    assert item["doi"] == "10.1000/ref-one"
    assert item["url"] == "https://doi.org/10.1000/ref-one"


def test_router_cited_by_ok(router_client, db):
    paper = _add_paper(db, doi=DOI)
    resp = router_client.get(f"/papers/{DOI}/cited_by")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["count"] == 1
    assert body["items"][0]["title"] == "Later Work"


def test_router_unknown_paper_404(router_client, db):
    resp = router_client.get("/papers/10.1000/nope/references")
    assert resp.status_code == 404


def test_router_doi_missing_is_not_verified(router_client, db):
    paper = _add_paper(db, doi=None)
    resp = router_client.get(f"/papers/{paper.id}/cited_by")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "not_verified"
    assert "未核实" in body["reason"]
    assert body["items"] == []
