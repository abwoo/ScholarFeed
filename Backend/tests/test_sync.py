"""Subscription sync (2026-11-30, C group): POST /subscriptions/sync.

Bidirectional sync, no master side. Key is the subscription UUID (the
client's UUID, stored as ``client_uuid``; backend-created rows resolve by
their stable uuid5 ``id``). Conflict rule is last-writer-wins on
``updated_at``. Deletion is a tombstone (soft delete: row kept with
``deleted_at``, sources removed). Only SQLite + TestClient + an in-memory
DB: no Postgres, no docker, no network. All fixtures are generic
example.com feeds; no personal subscription data.
"""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.deps import get_db
from api.main import app
from api.routers.subscriptions import subscription_uuid
from models import Base, SourceType, Subscription, SubscriptionSource, User

OLD = "2020-01-01T00:00:00Z"
MID = "2026-06-01T12:00:00Z"
NEW = "2026-11-30T12:00:00Z"
FUTURE = "2030-01-01T00:00:00Z"

CLIENT_A = "11111111-1111-4111-8111-111111111111"
CLIENT_B = "22222222-2222-4222-8222-222222222222"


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


def _add_server_subscription(db, name, url, updated_at=None):
    sub = Subscription(user_id=1, name=name, kind="feed")
    db.add(sub)
    db.flush()
    db.add(SubscriptionSource(subscription_id=sub.id, source_type=SourceType.RSS,
                              source_id=url))
    if updated_at is not None:
        sub.updated_at = dt.datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
    db.commit()
    db.refresh(sub)
    return sub


def _sync(client, changes, since=None):
    body: dict = {"changes": changes}
    if since is not None:
        body["since"] = since
    r = client.post("/subscriptions/sync", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _change(sub_id, updated_at=NEW, **fields):
    change = {"id": sub_id, "updated_at": updated_at}
    change.update(fields)
    return change


# --- 1. Push: a brand-new local subscription is created server-side ------

def test_push_new_local_subscription_creates_server_row(client, db):
    out = _sync(client, [_change(CLIENT_A, title="Feed A",
                                 feedURL="https://a.example/feed.xml")])
    assert out["applied"] == [CLIENT_A]
    assert out["rejected"] == []
    # The server maps the client's UUID to its own stable uuid5 id, and
    # stores the client's UUID so later changes resolve to this row.
    server_uuid = out["id_map"][CLIENT_A]
    listed = client.get("/subscriptions/").json()
    assert len(listed) == 1
    assert listed[0]["id"] == server_uuid
    assert listed[0]["title"] == "Feed A"
    assert listed[0]["feedURL"] == "https://a.example/feed.xml"
    assert listed[0]["client_uuid"] == CLIENT_A
    assert listed[0]["is_deleted"] is False
    assert listed[0]["updated_at"] is not None
    assert db.query(SubscriptionSource).count() == 1


def test_push_second_change_same_uuid_updates_instead_of_duplicating(client):
    _sync(client, [_change(CLIENT_A, title="Feed A",
                           feedURL="https://a.example/feed.xml")])
    out = _sync(client, [_change(CLIENT_A, title="Feed A Renamed")])
    assert out["applied"] == [CLIENT_A]
    assert out["id_map"] == {}
    listed = client.get("/subscriptions/").json()
    assert len(listed) == 1
    assert listed[0]["title"] == "Feed A Renamed"


# --- 2. Pull: server rows come back, filtered by `since` ------------------

def test_pull_first_sync_returns_all_server_subscriptions(client, db):
    sub = _add_server_subscription(db, "Server Feed", "https://s.example/rss")
    out = _sync(client, [])
    assert out["applied"] == []
    ids = {c["id"] for c in out["changes"]}
    assert subscription_uuid(sub.id) in ids
    mine = next(c for c in out["changes"] if c["id"] == subscription_uuid(sub.id))
    assert mine["title"] == "Server Feed"
    assert mine["is_deleted"] is False


def test_pull_since_returns_only_newer_rows(client, db):
    _add_server_subscription(db, "Old Feed", "https://old.example/rss",
                             updated_at=OLD)
    fresh = _add_server_subscription(db, "Fresh Feed", "https://new.example/rss")
    out = _sync(client, [], since=MID)
    ids = {c["id"] for c in out["changes"]}
    assert subscription_uuid(fresh.id) in ids
    assert len(out["changes"]) == 1


# --- 3. Conflict: last-writer-wins on updated_at --------------------------

def test_conflict_remote_newer_rejects_local_change(client, db):
    sub = _add_server_subscription(db, "Server Title", "https://s.example/rss",
                                   updated_at=FUTURE)
    server_id = subscription_uuid(sub.id)
    out = _sync(client, [_change(server_id, updated_at=MID,
                                 title="Local Title")])
    assert out["rejected"] == [{"id": server_id, "reason": "对方更新",
                                "code": "remote_newer"}]
    assert server_id not in out["applied"]
    # The winning remote version is returned so the client can apply it.
    assert any(c["id"] == server_id and c["title"] == "Server Title"
               for c in out["changes"])
    assert client.get("/subscriptions/").json()[0]["title"] == "Server Title"


def test_conflict_winner_returned_even_when_older_than_since(client, db):
    """A rejected change's winning remote version is returned even when
    the client's watermark is already past it — otherwise the client
    would keep its losing value forever (rejected on every push, winner
    skipped on every pull)."""
    sub = _add_server_subscription(db, "Server Title", "https://s.example/rss",
                                   updated_at=FUTURE)
    server_id = subscription_uuid(sub.id)
    out = _sync(client, [_change(server_id, updated_at=MID,
                                 title="Local Title")],
                since="2031-01-01T00:00:00Z")
    assert out["rejected"] == [{"id": server_id, "reason": "对方更新",
                                "code": "remote_newer"}]
    assert any(c["id"] == server_id and c["title"] == "Server Title"
               for c in out["changes"])


def test_conflict_local_newer_applies(client, db):
    sub = _add_server_subscription(db, "Server Title", "https://s.example/rss",
                                   updated_at=OLD)
    server_id = subscription_uuid(sub.id)
    out = _sync(client, [_change(server_id, updated_at=NEW,
                                 title="Local Title")])
    assert out["applied"] == [server_id]
    assert out["rejected"] == []
    assert client.get("/subscriptions/").json()[0]["title"] == "Local Title"


# --- 4. Tombstone: delete propagates, resurrect needs a newer edit --------

def test_tombstone_push_hides_subscription_but_keeps_row(client, db):
    sub = _add_server_subscription(db, "Doomed", "https://d.example/rss",
                                   updated_at=OLD)
    server_id = subscription_uuid(sub.id)
    out = _sync(client, [_change(server_id, updated_at=NEW, is_deleted=True,
                                 deleted_at=NEW)])
    assert out["applied"] == [server_id]
    assert client.get("/subscriptions/").json() == []
    assert client.get("/feeds/").json() == {"feeds": []}
    # The row survives as a tombstone (sources removed) so other devices
    # can still learn the deletion.
    db.expire_all()
    row = db.query(Subscription).filter(Subscription.id == sub.id).one()
    assert row.deleted_at is not None
    assert row.enabled is False
    assert db.query(SubscriptionSource).count() == 0
    # ... and the tombstone is what a second device pulls.
    out2 = _sync(client, [], since=OLD)
    tomb = next(c for c in out2["changes"] if c["id"] == server_id)
    assert tomb["is_deleted"] is True
    assert tomb["deleted_at"] is not None


def test_tombstone_for_unknown_id_is_acknowledged_not_an_error(client):
    out = _sync(client, [_change(CLIENT_A, updated_at=NEW, is_deleted=True,
                                 deleted_at=NEW)])
    assert out["applied"] == [CLIENT_A]
    assert out["rejected"] == []


def test_resurrect_needs_edit_newer_than_tombstone(client, db):
    sub = _add_server_subscription(db, "Back", "https://b.example/rss",
                                   updated_at=OLD)
    server_id = subscription_uuid(sub.id)
    _sync(client, [_change(server_id, updated_at=NEW, is_deleted=True,
                           deleted_at=NEW)])
    assert client.get("/subscriptions/").json() == []
    # An older edit loses to the tombstone.
    out = _sync(client, [_change(server_id, updated_at=MID,
                                 title="Too Late")])
    assert out["rejected"] == [{"id": server_id, "reason": "对方更新",
                                "code": "remote_newer"}]
    assert client.get("/subscriptions/").json() == []
    # A newer edit resurrects the row (tombstone cleared, feed re-added).
    out = _sync(client, [_change(server_id, updated_at=FUTURE, title="Back Again",
                                 feedURL="https://b.example/rss")])
    assert out["applied"] == [server_id]
    listed = client.get("/subscriptions/").json()
    assert len(listed) == 1
    assert listed[0]["title"] == "Back Again"
    assert listed[0]["is_deleted"] is False


def test_delete_endpoint_is_a_tombstone_visible_to_sync(client, db):
    sub = _add_server_subscription(db, "Gone", "https://g.example/rss")
    server_id = subscription_uuid(sub.id)
    r = client.delete(f"/subscriptions/{server_id}")
    assert r.status_code == 200
    assert r.json()["is_deleted"] is True
    assert client.get("/subscriptions/").json() == []
    assert client.delete(f"/subscriptions/{server_id}").status_code == 404
    out = _sync(client, [], since=OLD)
    assert any(c["id"] == server_id and c["is_deleted"] is True
               for c in out["changes"])


# --- 5. One bad change never fails the batch -------------------------------

def test_one_bad_change_rejected_individually_rest_applied(client):
    out = _sync(client, [
        _change(CLIENT_A, title="Good Feed",
                feedURL="https://good.example/rss"),
        _change(CLIENT_B, title="Bad Feed", updateFrequency="fortnightly"),
    ])
    assert out["applied"] == [CLIENT_A]
    assert len(out["rejected"]) == 1
    assert out["rejected"][0]["id"] == CLIENT_B
    assert out["rejected"][0]["reason"] == "更新频率无效"
    assert out["rejected"][0]["code"] == "unknown_frequency"
    listed = client.get("/subscriptions/").json()
    assert [s["title"] for s in listed] == ["Good Feed"]
