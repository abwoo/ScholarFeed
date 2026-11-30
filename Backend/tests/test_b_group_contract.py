"""B group contract regressions (2026-11-30):
1. GET /subscriptions/ returns the iOS-decodable shape: ``id`` is a stable
   UUID string (uuid5 of the integer db id), plus ``feedURL``, ``title``,
   ``sourceType``, ``category``; the integer key survives as ``db_id``.
2. GET /papers/{id} for a missing id returns HTTP 404 (was 200 +
   {"error": "not found"}).
3. GET/POST /papers/{id}/summary is an extractive, abstract-only summary:
   fields are sentences copied from the abstract, never invented; a paper
   with no abstract returns empty fields + has_abstract=False.

Runs against an in-memory SQLite DB via a get_db dependency override;
no network, no Postgres, no Docker.
"""
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.deps import get_db
from api.main import app
from models import Base, Paper, SourceType, Subscription, SubscriptionSource, User

ABSTRACT = (
    "We investigate whether closed-loop EEG neurofeedback improves motor imagery decoding. "
    "We recorded 64-channel EEG from 20 participants and trained a Riemannian classifier. "
    "We found decoding accuracy increased significantly after neurofeedback training. "
    "However, the sample was small and the effect remains to be replicated."
)


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = TestingSession()
    user = User(email="b-group-test@example.com")
    db.add(user)
    db.flush()
    # Subscription with a real RSS feed source + OPML category.
    sub = Subscription(user_id=user.id, name="Example Neuroscience Feed", kind="feed")
    db.add(sub)
    db.flush()
    db.add(SubscriptionSource(
        subscription_id=sub.id, source_type=SourceType.RSS,
        source_id="https://example.org/feed.xml", category="Test Category"))
    # Subscription with no sources (keyword-style): no feed URL to invent.
    db.add(Subscription(user_id=user.id, name="decoding", kind="keyword"))
    # Paper with an abstract + DOI, and one with no abstract at all.
    paper = Paper(title="Closed-loop neurofeedback decoding", abstract=ABSTRACT,
                  doi="10.1234/test-paper", journal_name="Example Journal")
    db.add(paper)
    db.add(Paper(title="No abstract paper", abstract=None, doi="10.1234/no-abstract"))
    db.commit()
    paper_id, paper_doi = paper.id, paper.doi
    sub_id = sub.id

    def override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as c:
            c.paper_id = paper_id
            c.paper_doi = paper_doi
            c.sub_id = sub_id
            yield c
    finally:
        app.dependency_overrides.pop(get_db, None)
        db.close()


def test_subscriptions_ios_shape(client):
    r = client.get("/api/v1/subscriptions/")
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 2
    feed = next(x for x in rows if x["db_id"] == client.sub_id)
    # id is a legal UUID string, stable across calls, derived from the db id.
    parsed = uuid.UUID(feed["id"])
    assert str(parsed) == feed["id"]
    assert feed["id"] == str(uuid.uuid5(uuid.NAMESPACE_URL,
                                        f"scholarfeed:subscription:{client.sub_id}"))
    assert feed["title"] == "Example Neuroscience Feed"
    assert feed["name"] == "Example Neuroscience Feed"  # legacy field kept
    assert feed["feedURL"] == "https://example.org/feed.xml"
    assert feed["sourceType"] == "rss"
    assert feed["category"] == "Test Category"
    assert feed["enabled"] is True
    assert feed["sources"] == [{"type": "rss", "id": "https://example.org/feed.xml"}]
    # Second call returns the same UUID (not random per request).
    assert client.get("/api/v1/subscriptions/").json()[0]["id"] == feed["id"]
    # Bare route serves the same shape.
    assert client.get("/subscriptions/").json()[0]["id"] == feed["id"]


def test_subscriptions_no_source_has_null_feed_url_not_invented(client):
    rows = client.get("/api/v1/subscriptions/").json()
    keyword = next(x for x in rows if x["kind"] == "keyword")
    assert keyword["feedURL"] is None
    assert keyword["title"] == "decoding"


def test_get_missing_paper_returns_404(client):
    for path in ("/papers/999999", "/api/v1/papers/999999",
                 "/api/v1/papers/10.1234/does-not-exist"):
        r = client.get(path)
        assert r.status_code == 404, path
        assert r.json().get("detail") == "paper not found"


def test_get_existing_paper_still_200(client):
    r = client.get(f"/api/v1/papers/{client.paper_id}")
    assert r.status_code == 200
    assert r.json()["id"] == client.paper_doi


def test_summary_extracts_from_abstract(client):
    r = client.get(f"/api/v1/papers/{client.paper_id}/summary")
    assert r.status_code == 200
    body = r.json()
    assert body["basis"] == "abstract"
    assert body["has_abstract"] is True
    for field in ("research_question", "method", "result", "limitations"):
        assert field in body and isinstance(body[field], str)
    assert "closed-loop" in body["research_question"].lower() \
        or "investigate" in body["research_question"].lower()
    assert "64-channel" in body["method"]
    assert "increased significantly" in body["result"]
    assert "small" in body["limitations"].lower()
    # Every non-empty field is a sentence copied from the abstract.
    for field in ("research_question", "method", "result", "limitations"):
        if body[field]:
            assert body[field] in ABSTRACT
    # POST alias returns the same payload.
    assert client.post(f"/api/v1/papers/{client.paper_id}/summary").json() == body


def test_summary_no_abstract_returns_empty_fields(client):
    r = client.get("/api/v1/papers/10.1234/no-abstract/summary")  # DOI with a slash, unencoded
    assert r.status_code == 200
    body = r.json()
    assert body["has_abstract"] is False
    assert body["research_question"] == ""
    assert body["method"] == ""
    assert body["result"] == ""
    assert body["limitations"] == ""


def test_summary_missing_paper_returns_404(client):
    assert client.get("/api/v1/papers/999999/summary").status_code == 404
    assert client.post("/api/v1/papers/999999/summary").status_code == 404
