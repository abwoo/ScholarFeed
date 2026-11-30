"""Wiring regression tests (Group A): the previously-empty endpoints now read
the real database, and the digest task persists a Digest row.

Only SQLite + TestClient + an in-memory DB: no Postgres, no docker, no network
(except a loopback HTTP server for the feed-health persistence check).
"""
import datetime as dt
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import scheduler.tasks as tasks
from adapters.rss.opml import parse_opml
from api.deps import get_db
from api.main import app
from models import (
    Base, Digest, FeedHealth, Paper, PaperAuthor, ResearchInterest,
    SourceType, Subscription, SubscriptionSource, User,
)

RSS_BODY = (b'<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>'
            b'<item><title>Fresh paper</title><link>https://example.org/1</link>'
            b'<pubDate>Mon, 24 Nov 2026 10:00:00 GMT</pubDate></item>'
            b'</channel></rss>')


class _RSSHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/rss+xml")
        self.send_header("Content-Length", str(len(RSS_BODY)))
        self.end_headers()
        self.wfile.write(RSS_BODY)

    def log_message(self, *a):
        pass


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
    # Context manager: closes the TestClient portal (and its socket) on teardown.
    with TestClient(app) as c:
        yield c


def _add_subscription(db, name, url, category):
    sub = Subscription(user_id=1, name=name, kind="feed")
    db.add(sub)
    db.flush()
    db.add(SubscriptionSource(subscription_id=sub.id, source_type=SourceType.RSS,
                              source_id=url, category=category))
    db.commit()
    return sub


def _add_paper(db, title, abstract, hours_ago=2, author=None):
    p = Paper(title=title, abstract=abstract,
              published_date=dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours_ago))
    db.add(p)
    db.flush()
    if author:
        db.add(PaperAuthor(paper_id=p.id, name=author))
    db.commit()
    return p


# --- 1. GET /feeds/ ---

def test_list_feeds_empty_when_no_subscriptions(client):
    r = client.get("/feeds/")
    assert r.status_code == 200
    assert r.json()["feeds"] == []


def test_list_feeds_returns_db_subscriptions(client, db):
    _add_subscription(db, "Feed One", "https://example.org/feed1.xml", "Journals")
    _add_subscription(db, "Feed Two", "https://example.org/feed2.xml", "Preprints")
    r = client.get("/feeds/")
    assert r.status_code == 200
    feeds = r.json()["feeds"]
    assert len(feeds) == 2
    assert {f["source_id"] for f in feeds} == {
        "https://example.org/feed1.xml", "https://example.org/feed2.xml"}
    assert {f["subscription_name"] for f in feeds} == {"Feed One", "Feed Two"}
    # Same router under /api/v1 serves the same data.
    assert len(client.get("/api/v1/feeds/").json()["feeds"]) == 2


# --- 2. GET /feeds/opml/export ---

def test_opml_export_roundtrips_db_subscriptions(client, db):
    _add_subscription(db, "Feed One", "https://example.org/feed1.xml", "Journals")
    _add_subscription(db, "Feed Two", "https://example.org/feed2.xml", "Preprints")
    r = client.get("/feeds/opml/export")
    assert r.status_code == 200
    parsed = parse_opml(r.json()["opml"])
    assert parsed["feeds"] == 2
    assert parsed["unique_urls"] == 2
    assert {e["url"] for e in parsed["entries"]} == {
        "https://example.org/feed1.xml", "https://example.org/feed2.xml"}


# --- 3. GET /health/feeds + persistence ---

def test_feed_health_returns_persisted_rows(client, db):
    db.add(FeedHealth(source_id="https://example.org/feed1.xml", status="ok",
                      http_status=200, items=5, detail="kind=rss status=OK"))
    db.commit()
    r = client.get("/health/feeds")
    assert r.status_code == 200
    feeds = r.json()["feeds"]
    assert len(feeds) == 1
    assert feeds[0]["source_id"] == "https://example.org/feed1.xml"
    assert feeds[0]["status"] == "ok" and feeds[0]["items"] == 5


def test_check_feed_health_task_persists_row(db):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _RSSHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        result = tasks.check_feed_health.run(f"http://127.0.0.1:{srv.server_port}/feed.xml")
    finally:
        srv.shutdown()
        srv.server_close()
    assert result["ok"] is True and result["status"] == "ok"
    assert result["persisted"] is True
    rows = db.query(FeedHealth).all()
    assert len(rows) == 1
    assert rows[0].source_id == f"http://127.0.0.1:{srv.server_port}/feed.xml"
    assert rows[0].status == "ok" and rows[0].items == 1


# --- 4. GET /search ---

def test_search_hits_title_word_only(client, db):
    _add_paper(db, "EEG decoding with deep networks",
               "Brain-computer interface decoding from scalp EEG.", author="Ada Lovelace")
    _add_paper(db, "Photosynthesis in desert plants",
               "How succulents conserve water under drought.", author="Marie Curie")
    r = client.get("/search/", params={"q": "EEG"})
    assert r.status_code == 200
    results = r.json()["results"]
    assert len(results) == 1
    assert "EEG" in results[0]["title"]
    # Author-name search also works (LIKE over authors).
    r2 = client.get("/search/", params={"q": "Curie"})
    assert len(r2.json()["results"]) == 1
    assert r2.json()["results"][0]["title"] == "Photosynthesis in desert plants"


def test_search_semantic_reports_unavailable_not_fake_results(client, db):
    _add_paper(db, "EEG decoding with deep networks", "Brain-computer interface.")
    r = client.get("/search/", params={"q": "EEG", "mode": "semantic"})
    assert r.status_code == 200
    body = r.json()
    assert body["semantic_available"] is False
    assert body["results"] == []


# --- 5. generate_daily_digest ---

def test_generate_daily_digest_persists_digest(client, db):
    db.add(ResearchInterest(user_id=1, keyword="EEG", cluster="neuroscience", weight=1.0))
    _add_paper(db, "EEG decoding with deep networks",
               "Brain-computer interface decoding from scalp EEG.", hours_ago=2)
    _add_paper(db, "Motor imagery classification",
               "EEG motor imagery with Riemannian geometry.", hours_ago=5)
    _add_paper(db, "Photosynthesis in desert plants",
               "How succulents conserve water under drought.", hours_ago=8)
    result = tasks.generate_daily_digest.run(user_id=1)
    assert result["persisted"] is True
    assert result["paper_count"] == 3
    assert result["digest_id"] is not None
    rows = db.query(Digest).all()
    assert len(rows) == 1
    assert rows[0].body_markdown.strip() != ""
    assert len(rows[0].paper_ids) == 3
    # Relevance-first: the EEG paper (keyword hit) ranks above the unrelated one.
    assert rows[0].paper_ids[0] == db.query(Paper).filter(
        Paper.title.like("%EEG decoding%")).first().id
    # The persisted digest is served by the API.
    today = client.get("/digests/today")
    assert today.status_code == 200
    assert len(today.json()["papers"]) == 3
    # Second run same day updates instead of duplicating.
    tasks.generate_daily_digest.run(user_id=1)
    assert db.query(Digest).count() == 1


def test_generate_daily_digest_empty_library_still_persists(client, db):
    result = tasks.generate_daily_digest.run(user_id=1)
    assert result["persisted"] is True
    assert result["paper_count"] == 0
    rows = db.query(Digest).all()
    assert len(rows) == 1
    assert rows[0].body_markdown.strip() != ""


# --- 6. OPML import persists to the DB (D group, 2026-11-30) ---

_OPML_TWO = """<?xml version="1.0"?><opml version="2.0"><head><title>t</title></head><body>
<outline text="EEG" title="EEG"><outline type="rss" text="A" xmlUrl="https://a.example/feed.xml" htmlUrl="https://a.example/"/></outline>
<outline text="AI" title="AI"><outline type="rss" text="B" xmlUrl="https://b.example/rss" htmlUrl=""/></outline>
</body></opml>"""


def test_opml_import_persists_subscriptions(client, db):
    r = client.post("/feeds/opml/import", params={"opml_text": _OPML_TWO})
    assert r.status_code == 200
    body = r.json()
    assert body["feeds"] == 2 and body["unique_urls"] == 2
    assert body["imported"] == 2 and body["skipped_existing"] == 0
    # The imported feeds are now listed by the real endpoint ...
    listed = client.get("/feeds/")
    assert listed.status_code == 200
    assert len(listed.json()["feeds"]) == 2
    # ... and round-trip through export.
    exported = client.get("/feeds/opml/export")
    assert exported.json()["opml"].count("xmlUrl=") == 2


def test_opml_import_second_run_skips_existing(client, db):
    client.post("/feeds/opml/import", params={"opml_text": _OPML_TWO})
    r = client.post("/feeds/opml/import", params={"opml_text": _OPML_TWO})
    assert r.status_code == 200
    assert r.json()["imported"] == 0
    assert r.json()["skipped_existing"] == 2
    assert len(client.get("/feeds/").json()["feeds"]) == 2
