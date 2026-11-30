"""Blank-delivery regression tests (2026-11-30 user feedback, backend side).

ScholarFeed ships empty: no preset categories, no preset subscriptions,
no example papers, no user-settable digest size. These tests lock that
in with only synthetic / generic data (example.* URLs, invented group
names) — never any personal subscription list.

Coverage:
  (a) OPML import: generic text with groups, several xmlUrls, one
      group outline without xmlUrl -> parse -> persist -> re-import
      is a no-op (same counts).
  (b) Empty state: a fresh DB answers every list endpoint with empty
      lists, not examples.
  (c) Collections: user-created groups (POST) and deletion (DELETE);
      deleting a group ungroups its feeds instead of deleting them.
  (d) Subscription deletion: the subscription (and its sources) stop
      appearing; re-delete is 404.
  (e) Digest with no papers: empty digest, no error, no invented papers.
  (f) No preset defaults left: poll tasks poll nothing by default, the
      digest cap is one internal constant, the demo seed is dry-run.
"""
import datetime as dt
import importlib.util
import pathlib
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import scheduler.tasks as tasks
from adapters.rss.opml import parse_opml
from api.deps import get_db
from api.main import app
from api.routers.feeds import collection_uuid
from intelligence.digest import build_digest
import intelligence.digest as digest_mod
import ingestion.scheduler as ingestion_scheduler
from models import (
    Base, Digest, StoredCollection, Subscription, SubscriptionSource, User,
)

# Generic OPML text: two groups with feeds, one feed URL duplicated
# across groups, one group outline with no xmlUrl and no children.
GENERIC_OPML = """<?xml version="1.0"?><opml version="2.0"><head><title>t</title></head><body>
<outline text="General Science" title="General Science">
<outline type="rss" text="Journal A" xmlUrl="https://a.example/feed.xml" htmlUrl="https://a.example/"/>
<outline type="rss" text="Journal B" xmlUrl="https://b.example/rss" htmlUrl=""/>
</outline>
<outline text="Preprints" title="Preprints">
<outline type="rss" text="Journal B again" xmlUrl="https://b.example/rss" htmlUrl=""/>
<outline type="rss" text="Archive C" xmlUrl="https://c.example/atom" htmlUrl=""/>
</outline>
<outline text="Empty Group" title="Empty Group"></outline>
</body></opml>"""

ONE_FEED_OPML = """<?xml version="1.0"?><opml version="2.0"><head><title>t</title></head><body>
<outline text="Reading List" title="Reading List">
<outline type="rss" text="Journal A" xmlUrl="https://a.example/feed.xml" htmlUrl="https://a.example/"/>
</outline>
</body></opml>"""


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


def _collections_by_name(client):
    r = client.get("/feeds/collections")
    assert r.status_code == 200
    return {c["name"]: c for c in r.json()["collections"]}


# --- (a) OPML import: parse -> persist -> re-import is a no-op ----------

def test_opml_generic_text_parse_counts():
    r = parse_opml(GENERIC_OPML)
    assert r["categories"] == 3
    assert sorted(r["category_names"]) == ["Empty Group", "General Science", "Preprints"]
    assert r["feeds"] == 4  # includes the duplicated URL as a second entry
    assert r["unique_urls"] == 3


def test_opml_import_twice_is_stable(client, db):
    first = client.post("/feeds/opml/import", params={"opml_text": GENERIC_OPML})
    assert first.status_code == 200
    body = first.json()
    assert body["feeds"] == 4 and body["unique_urls"] == 3
    assert body["imported"] == 3 and body["skipped_existing"] == 0
    assert body["collections_stored"] == 3  # incl. the empty group
    assert {c["name"] for c in body["collections"]} == {
        "Empty Group", "General Science", "Preprints"}
    assert len(client.get("/feeds/").json()["feeds"]) == 3
    colls = _collections_by_name(client)
    assert colls["Empty Group"]["feed_count"] == 0
    assert colls["General Science"]["feed_count"] == 2
    assert colls["Preprints"]["feed_count"] == 1  # B deduped by URL

    second = client.post("/feeds/opml/import", params={"opml_text": GENERIC_OPML})
    assert second.status_code == 200
    assert second.json()["imported"] == 0
    assert second.json()["skipped_existing"] == 3
    assert second.json()["collections_stored"] == 3
    assert len(client.get("/feeds/").json()["feeds"]) == 3
    assert len(client.get("/subscriptions/").json()) == 3


# --- (b) Empty state: fresh DB returns empty lists, not examples --------

def test_empty_state_returns_empty_lists(client, db):
    assert client.get("/subscriptions/").json() == []
    assert client.get("/feeds/").json() == {"feeds": []}
    assert client.get("/feeds/collections").json() == {"collections": []}
    assert client.get("/papers/").json() == []
    assert client.get("/digests/").json() == []
    assert client.get("/digests/today").status_code == 404
    assert client.get("/search/", params={"q": "anything"}).json()["results"] == []


# --- (c) Collections: user-created, deletable, feeds survive ungrouped --

def test_collection_create_and_delete_ungroups_feeds(client, db):
    created = client.post("/feeds/collections", params={"name": "Reading List"})
    assert created.status_code == 200
    assert created.json()["created"] is True
    coll_id = created.json()["id"]

    again = client.post("/feeds/collections", params={"name": "Reading List"})
    assert again.json()["created"] is False
    assert again.json()["id"] == coll_id

    assert client.post("/feeds/collections", params={"name": "  "}).status_code == 400

    client.post("/feeds/opml/import", params={"opml_text": ONE_FEED_OPML})
    colls = _collections_by_name(client)
    assert colls["Reading List"]["feed_count"] == 1

    deleted = client.delete(f"/feeds/collections/{coll_id}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] == "Reading List"
    assert deleted.json()["ungrouped_feeds"] == 1
    assert deleted.json()["had_stored_row"] is True

    assert "Reading List" not in _collections_by_name(client)
    feeds = client.get("/feeds/").json()["feeds"]
    assert len(feeds) == 1  # the feed itself survives, ungrouped
    assert feeds[0]["category"] is None
    assert db.query(StoredCollection).count() == 0
    assert client.delete(f"/feeds/collections/{coll_id}").status_code == 404


def test_collection_delete_derived_only_group(client, db):
    # A group that exists only as a category string on sources (no
    # StoredCollection row) deletes the same way: category cleared.
    sub = Subscription(user_id=1, name="Journal A", kind="feed")
    db.add(sub)
    db.flush()
    db.add(SubscriptionSource(subscription_id=sub.id, source_type="rss",
                              source_id="https://a.example/feed.xml",
                              category="Loose Group"))
    db.commit()
    coll_id = collection_uuid("Loose Group")
    assert "Loose Group" in _collections_by_name(client)

    deleted = client.delete(f"/feeds/collections/{coll_id}")
    assert deleted.status_code == 200
    assert deleted.json()["had_stored_row"] is False
    assert deleted.json()["ungrouped_feeds"] == 1
    assert "Loose Group" not in _collections_by_name(client)
    assert client.get("/feeds/").json()["feeds"][0]["category"] is None
    assert client.delete("/feeds/collections/00000000-0000-0000-0000-000000000000").status_code == 404


# --- (d) Subscription deletion: gone from every list afterwards ----------

def test_subscription_delete_removes_it(client, db):
    client.post("/feeds/opml/import", params={"opml_text": ONE_FEED_OPML})
    subs = client.get("/subscriptions/").json()
    assert len(subs) == 1
    uuid_id, db_id = subs[0]["id"], subs[0]["db_id"]
    assert len(client.get("/feeds/").json()["feeds"]) == 1

    # Delete by the UUID string (the id the API returns / iOS holds).
    r = client.delete(f"/subscriptions/{uuid_id}")
    assert r.status_code == 200
    assert r.json()["db_id"] == db_id
    assert client.get("/subscriptions/").json() == []
    assert client.get("/feeds/").json() == {"feeds": []}
    assert db.query(SubscriptionSource).count() == 0
    # The user's collection itself survives, now empty.
    assert _collections_by_name(client)["Reading List"]["feed_count"] == 0
    assert client.delete(f"/subscriptions/{uuid_id}").status_code == 404
    assert client.delete("/subscriptions/9999").status_code == 404

    # Delete by integer db_id works too.
    client.post("/feeds/opml/import", params={"opml_text": ONE_FEED_OPML})
    db_id2 = client.get("/subscriptions/").json()[0]["db_id"]
    assert client.delete(f"/subscriptions/{db_id2}").status_code == 200
    assert client.get("/subscriptions/").json() == []


# --- (e) Digest with no papers: empty, no error, nothing invented -------

def _paper_dict(i):
    # ids start at 1: build_digest keeps only truthy ids, so id 0 would
    # silently drop a paper from paper_ids.
    return {"id": i + 1, "title": f"Synthetic paper {i}", "abstract": "",
            "journal_name": "Journal A", "journal_tier": None,
            "published_date": None, "doi": None, "keywords": [],
            "relevance_score": 1.0}


def test_digest_empty_library_is_explicitly_empty():
    d = build_digest([], dt.date(2026, 11, 30))
    assert d["paper_ids"] == []
    assert d["top_n"] == 3
    assert "暂无" in d["body_markdown"]
    assert "## " not in d["body_markdown"]
    assert "Tier 1" not in d["body_markdown"]


def test_digest_cap_is_max_only_no_minimum_fill():
    assert len(build_digest([_paper_dict(i) for i in range(15)],
                            dt.date(2026, 11, 30))["paper_ids"]) == 12
    assert len(build_digest([_paper_dict(i) for i in range(2)],
                            dt.date(2026, 11, 30))["paper_ids"]) == 2


def test_generate_daily_digest_empty_library(client, db):
    result = tasks.generate_daily_digest.run(user_id=1)
    assert result["persisted"] is True
    assert result["paper_count"] == 0
    assert result["digest"]["paper_ids"] == []
    rows = db.query(Digest).all()
    assert len(rows) == 1
    assert "暂无" in rows[0].body_markdown
    today = client.get("/digests/today")
    assert today.status_code == 200
    assert today.json()["papers"] == []
    assert "暂无" in today.json()["body_markdown"]


# --- (f) No preset defaults left -----------------------------------------

def test_poll_tasks_poll_nothing_by_default(client, db):
    assert not hasattr(tasks, "VALIDATION_VERTICAL_QUERIES")
    r2 = tasks.poll_tier2.run()
    assert r2["sources"] == [] and r2["new"] == 0 and r2["duplicates"] == 0
    r1 = tasks.poll_tier1.run(user_id=1)
    assert r1["sources"] == [] and r1["new"] == 0 and r1["duplicates"] == 0
    assert db.query(Subscription).count() == 0


def test_digest_size_is_one_internal_constant():
    assert digest_mod.DIGEST_MAX_PAPERS == 12
    assert not hasattr(digest_mod, "DIGEST_SIZE")
    assert not hasattr(ingestion_scheduler, "TIER1_JOURNALS")
    from api.config import settings
    assert not any("min" in k or "max" in k
                   for k in type(settings).model_fields if "digest" in k)


def test_seed_demo_defaults_to_dry_run(monkeypatch, capsys):
    path = pathlib.Path(__file__).resolve().parents[1] / "seeds" / "seed_demo.py"
    spec = importlib.util.spec_from_file_location("seed_demo", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(sys, "argv", ["seed_demo.py"])
    assert mod.main() == 0
    out = capsys.readouterr().out
    assert "dry-run" in out and "no DB writes" in out
    # No preset category anywhere in the demo sources (3-tuples now).
    assert all(len(entry) == 3 for entry in mod.DEMO_SOURCES)
    assert "Journals" not in repr(mod.DEMO_SOURCES)
    assert "Preprints" not in repr(mod.DEMO_SOURCES)
    assert "Databases" not in repr(mod.DEMO_SOURCES)
