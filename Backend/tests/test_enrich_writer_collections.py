"""Group 3 (2026-11-30): enrich wiring + OPML collections persistence +
URL-stable subscription ids / duplicate-import regression.

No network: every enrichment call is mocked. SQLite + TestClient only.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import enrichment.enrich as enrich_mod
from adapters.base import RawItem
from api.deps import get_db
from api.main import app
from api.routers.feeds import collection_uuid
from api.routers.subscriptions import normalize_feed_url, subscription_uuid_for_url
from ingestion.writer import ingest_items
from models import Base, Paper, StoredCollection, Subscription, SubscriptionSource, User

_OPML_TWO = """<?xml version="1.0"?><opml version="2.0"><head><title>t</title></head><body>
<outline text="EEG" title="EEG"><outline type="rss" text="A" xmlUrl="https://a.example/feed.xml" htmlUrl="https://a.example/"/></outline>
<outline text="AI" title="AI"><outline type="rss" text="B" xmlUrl="https://b.example/rss" htmlUrl=""/></outline>
</body></opml>"""

_CROSSREF_MSG = {
    "container-title": ["Nature Neuroscience"],
    "author": [{"given": "Ada", "family": "Lovelace"},
               {"given": "Alan", "family": "Turing"}],
    "abstract": "<jats:p>We decode EEG.</jats:p>",
}

_OPENALEX_WORK = {
    "primary_location": {"source": {"display_name": "eLife"}},
    "authorships": [{"author": {"display_name": "Marie Curie"}}],
    "abstract_inverted_index": {"Sleep": [0], "staging": [1]},
}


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
    return TestClient(app)


def _paper_dict(**over):
    d = {"title": "EEG decoding", "abstract": None, "authors": [],
         "journal_name": None, "published_date": None,
         "doi": "10.1038/s41593-0001", "pmid": None, "arxiv_id": None,
         "url": "https://example.org/paper", "identifiers": {},
         "keywords": [], "status": "published"}
    d.update(over)
    return d


# --- 1. enrich_paper_dict -------------------------------------------------

def test_enrich_fills_missing_journal_authors_abstract(monkeypatch):
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", lambda doi, mailto="": _CROSSREF_MSG)
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex",
                        lambda doi: (_ for _ in ()).throw(AssertionError("must not fall back")))
    d = enrich_mod.enrich_paper_dict(_paper_dict())
    assert d["journal_name"] == "Nature Neuroscience"
    assert d["authors"] == ["Ada Lovelace", "Alan Turing"]
    assert d["abstract"] == "We decode EEG."
    assert d["enriched_from"] == "crossref"


def test_enrich_never_overwrites_existing_fields(monkeypatch):
    def _boom(*a, **k):
        raise AssertionError("no network call when nothing is missing")
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", _boom)
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", _boom)
    d = _paper_dict(journal_name="Science", authors=["X Y"], abstract="Already here.")
    out = enrich_mod.enrich_paper_dict(d)
    assert out is d and "enriched_from" not in d
    assert d["journal_name"] == "Science" and d["authors"] == ["X Y"]


def test_enrich_failure_is_silent_and_leaves_dict_untouched(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("network down")
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", _boom)
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", _boom)
    d = _paper_dict()
    out = enrich_mod.enrich_paper_dict(d)  # must not raise
    assert out is d and "enriched_from" not in d
    assert d["journal_name"] is None and d["authors"] == []


def test_enrich_falls_back_to_openalex_when_crossref_empty(monkeypatch):
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", lambda doi, mailto="": {})
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", lambda doi: _OPENALEX_WORK)
    d = enrich_mod.enrich_paper_dict(_paper_dict())
    assert d["journal_name"] == "eLife"
    assert d["authors"] == ["Marie Curie"]
    assert d["abstract"] == "Sleep staging"
    assert d["enriched_from"] == "openalex"


def test_enrich_skips_when_no_doi(monkeypatch):
    def _boom(*a, **k):
        raise AssertionError("no DOI, no lookup")
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", _boom)
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", _boom)
    d = _paper_dict(doi=None)
    assert enrich_mod.enrich_paper_dict(d) is d


# --- 2. ingestion writer --------------------------------------------------

def test_ingest_stores_paper_with_enriched_from_marker(db, monkeypatch):
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", lambda doi, mailto="": _CROSSREF_MSG)
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", lambda doi: {})
    counts = ingest_items(db, [RawItem(title="EEG decoding", doi="10.1038/s41593-0001",
                                       url="https://example.org/paper")])
    assert counts == {"stored": 1, "duplicates": 0, "skipped": 0,
                      "enriched": 1, "persisted": True}
    paper = db.query(Paper).one()
    assert paper.journal_name == "Nature Neuroscience"
    assert paper.enriched_from == "crossref"
    assert [a.name for a in paper.authors] == ["Ada Lovelace", "Alan Turing"]


def test_ingest_duplicate_doi_stores_once(db, monkeypatch):
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", lambda doi, mailto="": {})
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", lambda doi: {})
    item = RawItem(title="EEG decoding", doi="10.1038/s41593-0001")
    assert ingest_items(db, [item])["stored"] == 1
    second = ingest_items(db, [item])
    assert second["stored"] == 0 and second["duplicates"] == 1
    assert db.query(Paper).count() == 1


def test_ingest_skips_titleless_item_without_failing_run(db, monkeypatch):
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", lambda doi, mailto="": {})
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", lambda doi: {})
    counts = ingest_items(db, [RawItem(title="   "),
                               RawItem(title="Real paper", doi="10.1038/x")])
    assert counts["stored"] == 1 and counts["skipped"] == 1
    assert db.query(Paper).count() == 1


def test_poll_sources_persists_when_db_given(db, monkeypatch):
    from ingestion.scheduler import poll_sources
    monkeypatch.setattr(enrich_mod, "enrich_by_doi", lambda doi, mailto="": _CROSSREF_MSG)
    monkeypatch.setattr(enrich_mod, "enrich_via_openalex", lambda doi: {})

    class _Stub:
        def __init__(self, *a, **k):
            pass
        def fetch(self, since=None, **kw):
            return [RawItem(title="EEG decoding", doi="10.1038/s41593-0001"),
                    RawItem(title="Sleep staging", doi="10.1038/s41593-0002")]

    monkeypatch.setattr("ingestion.scheduler.get_adapter", lambda *a, **k: _Stub())
    report = poll_sources([{"source_type": "rss", "source_id": "https://x.example/f.xml"}],
                          db=db)
    assert report["new"] == 2
    assert report["ingest"]["stored"] == 2 and report["ingest"]["persisted"] is True
    assert db.query(Paper).count() == 2


# --- 3. URL-stable ids ----------------------------------------------------

def test_subscription_uuid_for_url_is_deterministic_and_url_keyed():
    url = "https://www.nature.com/nature.rss"
    assert subscription_uuid_for_url(url) == "4befaf75-ee38-54b9-bc17-c12fbac784d1"
    assert subscription_uuid_for_url(url) == subscription_uuid_for_url(url)
    assert subscription_uuid_for_url("https://a.example/feed.xml") == \
        "043f4bf8-0010-5b1b-8629-6ffe99d1bed7"
    assert subscription_uuid_for_url(url) != subscription_uuid_for_url(
        "https://www.science.org/rss")


def test_normalize_feed_url_lowercases_scheme_and_host_only():
    assert normalize_feed_url("  HTTPS://WWW.NATURE.COM/nature.rss  ") == \
        "https://www.nature.com/nature.rss"
    # Path case is preserved: /Feed.XML is not the same resource as /feed.xml.
    assert normalize_feed_url("https://a.example/Feed.XML") == "https://a.example/Feed.XML"
    assert normalize_feed_url("HTTPS://WWW.NATURE.COM/nature.rss") == \
        normalize_feed_url("https://www.nature.com/nature.rss")
    assert normalize_feed_url("") == ""


def test_collection_uuid_known_vectors():
    assert collection_uuid("EEG") == "f7bdfd9f-3abd-5148-b32c-27d2f7c541c8"
    assert collection_uuid("AI") == "1725b462-39a6-548e-bc20-f74f6eedc64a"


# --- 4. OPML import: collections persist, double import is a no-op -------

def test_opml_double_import_leaves_subscriptions_and_collections_unchanged(client, db):
    first = client.post("/feeds/opml/import", params={"opml_text": _OPML_TWO})
    assert first.status_code == 200
    assert first.json()["imported"] == 2
    assert {c["name"] for c in first.json()["collections"]} == {"EEG", "AI"}
    assert first.json()["collections_stored"] == 2
    assert first.json()["entries"][0]["uuid"] == subscription_uuid_for_url(
        "https://a.example/feed.xml")
    feeds_before = client.get("/feeds/").json()["feeds"]
    assert {f["uuid"] for f in feeds_before} == {
        subscription_uuid_for_url("https://a.example/feed.xml"),
        subscription_uuid_for_url("https://b.example/rss")}

    second = client.post("/feeds/opml/import", params={"opml_text": _OPML_TWO})
    assert second.status_code == 200
    assert second.json()["imported"] == 0 and second.json()["skipped_existing"] == 2
    assert second.json()["collections_stored"] == 2
    assert db.query(Subscription).count() == 2
    assert db.query(SubscriptionSource).count() == 2
    assert db.query(StoredCollection).count() == 2
    feeds_after = client.get("/feeds/").json()["feeds"]
    assert len(feeds_after) == 2
    assert {f["uuid"] for f in feeds_after} == {f["uuid"] for f in feeds_before}


def test_collections_endpoint_returns_persisted_groups(client, db):
    client.post("/feeds/opml/import", params={"opml_text": _OPML_TWO})
    r = client.get("/feeds/collections")
    assert r.status_code == 200
    by_name = {c["name"]: c for c in r.json()["collections"]}
    assert set(by_name) == {"EEG", "AI"}
    assert by_name["EEG"]["id"] == collection_uuid("EEG")
    assert by_name["EEG"]["feed_count"] == 1
    assert by_name["EEG"]["feed_uuids"] == [
        subscription_uuid_for_url("https://a.example/feed.xml")]
    assert by_name["AI"]["feed_uuids"] == [
        subscription_uuid_for_url("https://b.example/rss")]


def test_collections_endpoint_empty_when_nothing_imported(client):
    r = client.get("/feeds/collections")
    assert r.status_code == 200
    assert r.json()["collections"] == []


def test_opml_import_dedups_url_case_variants(client, db):
    variant = _OPML_TWO.replace("https://a.example/feed.xml",
                                "HTTPS://A.EXAMPLE/feed.xml")
    client.post("/feeds/opml/import", params={"opml_text": _OPML_TWO})
    r = client.post("/feeds/opml/import", params={"opml_text": variant})
    assert r.json()["imported"] == 0
    assert db.query(Subscription).count() == 2
