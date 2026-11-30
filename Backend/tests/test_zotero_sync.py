"""Zotero two-way sync routes + adapter (Group B, 2026-11-30).

All Zotero Web API calls are mocked (monkeypatched ``httpx.get`` /
``httpx.post``); no real Zotero call, no real key. The sync router is
mounted here on a throwaway FastAPI app at prefix ``/plugins`` — the
same prefix the upper layer registers in ``Backend/api/main.py`` (this
group may not edit main.py). Status reads the plugin store, so the
tests use the same throwaway-SQLite store fixture as test_plugins.py.
"""
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import plugins.zotero as zotero_module
from api.routers import zotero_sync
from plugins import store
from plugins.errors import PluginError, PluginNotConnectedError

FAKE_KEY = "test-key-not-real-12345"
FAKE_USER_ID = "1234567"


@pytest.fixture()
def fresh_store(monkeypatch, tmp_path):
    store.configure_database(f"sqlite:///{tmp_path}/plugins.db")
    store.reset_plugin_store()
    store.set_config("zotero", {"user_id": FAKE_USER_ID})
    yield
    store.reset_plugin_store()
    store.configure_database(None)


@pytest.fixture()
def client(fresh_store):
    app = FastAPI()
    app.include_router(zotero_sync.router, prefix="/plugins")
    with TestClient(app) as c:
        yield c


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}

    def json(self):
        return self._payload


REMOTE_ITEMS = [
    {"data": {"key": "ABCD1234", "title": "EEG decoding with deep nets",
              "creators": [{"creatorType": "author", "firstName": "Ada",
                            "lastName": "Lovelace"}],
              "date": "2024-05-01", "DOI": "10.1234/eeg.1",
              "url": "https://example.org/eeg1",
              "dateModified": "2026-11-20T10:00:00Z",
              "collections": ["COLL1"]}},
    {"data": {"key": "EFGH5678", "title": "Sleep staging from EEG",
              "creators": [{"creatorType": "author", "firstName": "Bo",
                            "lastName": "Zhang"}],
              "date": "2023", "DOI": "",
              "url": "", "dateModified": "2026-11-10T08:00:00Z"}},
]


def _fake_get_factory(seen):
    def fake_get(url, params=None, headers=None, timeout=None):
        seen.update(url=url, params=params or {}, headers=headers or {})
        return FakeResponse(200, REMOTE_ITEMS)
    return fake_get


# MARK: - Pull: field mapping

def test_pull_returns_full_item_fields(client, monkeypatch):
    monkeypatch.setenv("ZOTERO_API_KEY", FAKE_KEY)
    seen: dict = {}
    monkeypatch.setattr(httpx, "get", _fake_get_factory(seen))
    r = client.post("/plugins/zotero/pull", json={})
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 2
    first = body["items"][0]
    assert first == {"title": "EEG decoding with deep nets",
                     "authors": ["Ada Lovelace"], "year": 2024,
                     "doi": "10.1234/eeg.1", "url": "https://example.org/eeg1",
                     "key": "ABCD1234",
                     "updated_at": "2026-11-20T10:00:00Z",
                     "collection": "COLL1"}
    second = body["items"][1]
    assert second["authors"] == ["Bo Zhang"]
    assert second["year"] == 2023
    assert second["doi"] == "" and second["url"] == ""
    assert body["conflicts"] == []
    assert seen["url"].endswith(f"/users/{FAKE_USER_ID}/items")
    assert seen["headers"]["Zotero-API-Key"] == FAKE_KEY


def test_pull_with_collection_hits_collection_path(client, monkeypatch):
    monkeypatch.setenv("ZOTERO_API_KEY", FAKE_KEY)
    seen: dict = {}
    monkeypatch.setattr(httpx, "get", _fake_get_factory(seen))
    r = client.post("/plugins/zotero/pull", json={"collection": "COLL1"})
    assert r.status_code == 200
    assert seen["url"].endswith(f"/users/{FAKE_USER_ID}/collections/COLL1/items")


def test_pull_since_filters_older_items(client, monkeypatch):
    monkeypatch.setenv("ZOTERO_API_KEY", FAKE_KEY)
    monkeypatch.setattr(httpx, "get", _fake_get_factory({}))
    r = client.post("/plugins/zotero/pull",
                    json={"since": "2026-11-15T00:00:00Z"})
    assert r.status_code == 200
    assert r.json()["count"] == 1
    assert r.json()["items"][0]["key"] == "ABCD1234"


# MARK: - Pull / push without credentials: 502, never 404

def test_pull_without_key_is_502_with_setup_hint(client, monkeypatch):
    monkeypatch.delenv("ZOTERO_API_KEY", raising=False)
    r = client.post("/plugins/zotero/pull", json={})
    assert r.status_code == 502
    assert r.status_code != 404
    assert "未连接" in r.json()["detail"]
    assert "设置" in r.json()["detail"] and "Zotero" in r.json()["detail"]


def test_pull_without_user_id_is_502(client, monkeypatch, fresh_store):
    monkeypatch.setenv("ZOTERO_API_KEY", FAKE_KEY)
    store.set_config("zotero", {"user_id": ""})
    r = client.post("/plugins/zotero/pull", json={})
    assert r.status_code == 502
    assert "用户 ID" in r.json()["detail"]


def test_push_without_key_is_502(client, monkeypatch):
    monkeypatch.delenv("ZOTERO_API_KEY", raising=False)
    r = client.post("/plugins/zotero/push",
                    json={"papers": [{"title": "Some paper"}]})
    assert r.status_code == 502
    assert "未连接" in r.json()["detail"]


def test_push_empty_selection_is_400(client, monkeypatch):
    monkeypatch.setenv("ZOTERO_API_KEY", FAKE_KEY)
    r = client.post("/plugins/zotero/push", json={"papers": []})
    assert r.status_code == 400
    assert "未选中" in r.json()["detail"]


# MARK: - Push: success, failure, notes

def test_push_success_posts_papers_and_parented_note(client, monkeypatch):
    monkeypatch.setenv("ZOTERO_API_KEY", FAKE_KEY)
    seen: dict = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        seen.update(url=url, batch=json or [])
        return FakeResponse(200, {"successful": {"K1": {}, "K2": {}},
                                   "failed": {}})

    monkeypatch.setattr(httpx, "post", fake_post)
    r = client.post("/plugins/zotero/push", json={"papers": [
        {"title": "EEG decoding", "authors": ["Ada Lovelace"],
         "year": 2024, "doi": "10.1234/eeg.1",
         "url": "https://example.org/eeg1",
         "abstract": "We decode EEG.",
         "notes": "值得精读：方法可借鉴。"},
        {"title": "Sleep staging", "authors": ["Bo Zhang"],
         "year": 2023},
    ]})
    assert r.status_code == 200
    assert r.json()["pushed"] == 2
    assert r.json()["failed"] == {}
    batch = seen["batch"]
    assert len(batch) == 3  # 2 papers + 1 note parented to the first
    paper = batch[0]
    assert paper["itemType"] == "journalArticle"
    assert paper["title"] == "EEG decoding"
    assert paper["creators"] == [{"creatorType": "author",
                                  "firstName": "Ada",
                                  "lastName": "Lovelace"}]
    assert paper["DOI"] == "10.1234/eeg.1"
    assert paper["abstractNote"] == "We decode EEG."
    note = batch[1]
    assert note["itemType"] == "note"
    assert note["parentItem"] == paper["key"]
    assert "值得精读" in note["note"]
    assert batch[2]["title"] == "Sleep staging"


def test_push_auth_failure_is_502(client, monkeypatch):
    monkeypatch.setenv("ZOTERO_API_KEY", FAKE_KEY)

    def fake_post(url, json=None, headers=None, timeout=None):
        return FakeResponse(403, {})

    monkeypatch.setattr(httpx, "post", fake_post)
    r = client.post("/plugins/zotero/push",
                    json={"papers": [{"title": "EEG decoding"}]})
    assert r.status_code == 502
    assert "403" in r.json()["detail"]


def test_push_empty_title_is_502_not_silent(client, monkeypatch):
    monkeypatch.setenv("ZOTERO_API_KEY", FAKE_KEY)
    r = client.post("/plugins/zotero/push",
                    json={"papers": [{"title": "   "}]})
    assert r.status_code == 502
    assert "标题为空" in r.json()["detail"]


# MARK: - Conflicts: newest wins, with a named winner

def test_detect_conflicts_remote_newer_wins():
    local = [{"title": "EEG decoding", "doi": "10.1234/eeg.1",
              "updated_at": "2026-11-10T08:00:00Z"}]
    remote = [{"title": "EEG decoding", "doi": "10.1234/eeg.1",
               "updated_at": "2026-11-20T10:00:00Z"}]
    conflicts = zotero_module.detect_conflicts(local, remote)
    assert len(conflicts) == 1
    assert conflicts[0]["winner"] == "remote"
    assert conflicts[0]["newer_side"] == "Zotero"
    assert conflicts[0]["doi"] == "10.1234/eeg.1"


def test_detect_conflicts_local_newer_wins():
    local = [{"title": "Sleep staging",
              "updated_at": "2026-11-20T10:00:00Z"}]
    remote = [{"title": "Sleep staging",
               "updated_at": "2026-11-10T08:00:00Z"}]
    conflicts = zotero_module.detect_conflicts(local, remote)
    assert len(conflicts) == 1
    assert conflicts[0]["winner"] == "local"
    assert conflicts[0]["newer_side"] == "本地"


def test_detect_conflicts_no_conflict_on_tie_or_missing_stamp():
    local = [{"title": "A", "updated_at": "2026-11-20T10:00:00Z"},
             {"title": "B", "updated_at": ""},
             {"title": "C", "updated_at": "2026-11-20T10:00:00Z"}]
    remote = [{"title": "A", "updated_at": "2026-11-20T10:00:00Z"},
              {"title": "B", "updated_at": "2026-11-20T10:00:00Z"},
              {"title": "D", "updated_at": "2026-11-21T10:00:00Z"}]
    # Tie (A), missing local stamp (B), remote-only (D): none conflict.
    assert zotero_module.detect_conflicts(local, remote) == []


def test_pull_with_local_items_returns_conflicts(client, monkeypatch):
    monkeypatch.setenv("ZOTERO_API_KEY", FAKE_KEY)
    monkeypatch.setattr(httpx, "get", _fake_get_factory({}))
    r = client.post("/plugins/zotero/pull", json={"local_items": [
        {"title": "EEG decoding with deep nets", "doi": "10.1234/eeg.1",
         "updated_at": "2026-11-01T00:00:00Z"},
        {"title": "Sleep staging from EEG", "doi": "",
         "updated_at": "2026-11-25T00:00:00Z"},
    ]})
    assert r.status_code == 200
    conflicts = r.json()["conflicts"]
    assert len(conflicts) == 2
    assert {c["winner"] for c in conflicts} == {"remote", "local"}
    assert {c["newer_side"] for c in conflicts} == {"Zotero", "本地"}


# MARK: - Status

def test_status_unconnected_without_key(client, monkeypatch):
    monkeypatch.delenv("ZOTERO_API_KEY", raising=False)
    r = client.get("/plugins/zotero/status")
    assert r.status_code == 200
    body = r.json()
    assert body["connected"] is False
    assert body["has_key"] is False
    assert "未连接" in body["reason"]


def test_status_connected_with_key_and_user_id(client, monkeypatch):
    monkeypatch.setenv("ZOTERO_API_KEY", FAKE_KEY)
    r = client.get("/plugins/zotero/status")
    assert r.status_code == 200
    body = r.json()
    assert body["connected"] is True
    assert body["has_key"] is True
    assert body["user_id_configured"] is True
    assert body["reason"] == "已连接"


def test_status_unconnected_without_user_id(client, monkeypatch):
    monkeypatch.setenv("ZOTERO_API_KEY", FAKE_KEY)
    store.set_config("zotero", {"user_id": ""})
    r = client.get("/plugins/zotero/status")
    assert r.status_code == 200
    assert r.json()["connected"] is False
    assert r.json()["user_id_configured"] is False
    assert "用户 ID" in r.json()["reason"]
