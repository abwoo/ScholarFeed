"""Plugin system tests (Group B): registry, CRUD, enable/disable,
connection status, and the three adapters — all mocked, no real keys,
no real network. A fake key here is the literal string "test-key-...":
it is never a real credential and never leaves the test process.
"""
import os

import pytest
from fastapi.testclient import TestClient

import plugins.exa as exa
import plugins.obsidian as obsidian
import plugins.store as store
import plugins.zotero as zotero
from api.main import app
from plugins.errors import PluginError, PluginNotConnectedError
from plugins.registry import load_registry

FAKE_KEY = "test-key-not-real-12345"


@pytest.fixture(autouse=True)
def fresh_store(monkeypatch, tmp_path):
    # Every test gets its own throwaway SQLite file: install / enable /
    # delete / config write through to the plugin_records table there,
    # never to the app's real database file.
    store.configure_database(f"sqlite:///{tmp_path}/plugins.db")
    store.reset_plugin_store()
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    monkeypatch.delenv("ZOTERO_API_KEY", raising=False)
    monkeypatch.delenv("ZOTERO_USER_ID", raising=False)
    yield
    store.reset_plugin_store()
    store.configure_database(None)


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


# --- 1. Registry is data, not code ---

def test_registry_has_three_builtins_with_shared_fields():
    entries = load_registry()
    assert [e["id"] for e in entries] == ["exa", "obsidian", "zotero"]
    for e in entries:
        for field in ("id", "name", "description", "type", "capabilities",
                      "auth", "entry_url"):
            assert field in e, f"{e['id']} missing {field}"
    by_id = {e["id"]: e for e in entries}
    assert by_id["exa"]["type"] == "search"
    assert by_id["exa"]["auth"] == "api_key"
    assert by_id["exa"]["entry_url"] == "https://api.exa.ai"
    assert by_id["exa"]["key_env_var"] == "EXA_API_KEY"
    assert by_id["obsidian"]["type"] == "notes"
    assert by_id["obsidian"]["auth"] == "url_scheme"
    assert by_id["zotero"]["type"] == "reference"
    assert by_id["zotero"]["key_env_var"] == "ZOTERO_API_KEY"


# --- 2. GET /plugins: list + per-plugin connection status ---

def test_list_plugins_shows_three_builtins_disabled_unconnected(client):
    r = client.get("/plugins/")
    assert r.status_code == 200
    plugins = r.json()["plugins"]
    assert len(plugins) == 3
    by_id = {p["id"]: p for p in plugins}
    for p in plugins:
        assert p["enabled"] is False
        assert p["connected"] is False
        assert "未连接" in p["status_reason"]
        assert "has_key" in p and p["has_key"] is False
        assert FAKE_KEY not in r.text
    assert by_id["exa"]["connection_status"] == "not_connected"
    assert "API Key" in by_id["exa"]["status_reason"]
    assert "vault" in by_id["obsidian"]["status_reason"]
    # Same router under /api/v1 serves the same list.
    assert len(client.get("/api/v1/plugins/").json()["plugins"]) == 3


def test_env_key_makes_exa_connected_without_echoing_it(client, monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", FAKE_KEY)
    r = client.get("/plugins/")
    exa_row = next(p for p in r.json()["plugins"] if p["id"] == "exa")
    assert exa_row["connected"] is True
    assert exa_row["has_key"] is True
    assert FAKE_KEY not in r.text  # the key value is never echoed


# --- 3. POST /plugins: install builtin, add custom, validation ---

def test_delete_then_reinstall_builtin(client):
    assert client.delete("/plugins/exa").status_code == 200
    assert len(client.get("/plugins/").json()["plugins"]) == 2
    r = client.post("/plugins/", json={"builtin_id": "exa"})
    assert r.status_code == 201
    assert r.json()["id"] == "exa"
    assert len(client.get("/plugins/").json()["plugins"]) == 3


def test_add_custom_plugin_and_duplicate_is_409(client):
    body = {"name": "我的检索", "type": "search",
            "entry_url": "https://example.org/search",
            "description": "自备的检索入口", "capabilities": ["检索"]}
    r = client.post("/plugins/", json=body)
    assert r.status_code == 201
    created = r.json()
    assert created["name"] == "我的检索"
    assert created["is_builtin"] is False
    assert created["enabled"] is False
    # Custom plugin defaults to auth=api_key with no key pasted: honest
    # 未连接, never faked as connected.
    assert created["connected"] is False
    assert created["has_key"] is False
    # Duplicate custom id -> 409.
    assert client.post("/plugins/", json=body).status_code == 409


def test_add_custom_plugin_requires_name_type_entry_url(client):
    assert client.post("/plugins/", json={"type": "search",
                                          "entry_url": "https://x.org"}).status_code == 400
    assert client.post("/plugins/", json={"name": "X",
                                          "entry_url": "https://x.org"}).status_code == 400
    assert client.post("/plugins/", json={"name": "X",
                                          "type": "search"}).status_code == 400


def test_install_unknown_builtin_is_404(client):
    assert client.post("/plugins/", json={"builtin_id": "nope"}).status_code == 404


def test_post_with_api_key_connects_but_never_echoes(client):
    r = client.post("/plugins/", json={"name": "自备搜索", "type": "search",
                                       "entry_url": "https://example.org",
                                       "api_key": FAKE_KEY})
    assert r.status_code == 201
    assert r.json()["connected"] is True
    assert r.json()["has_key"] is True
    assert FAKE_KEY not in r.text
    listed = client.get("/plugins/").json()["plugins"]
    assert FAKE_KEY not in str(listed)


# --- 4. enable / disable / delete / disconnect / config ---

def test_enable_disable_toggle(client):
    r = client.post("/plugins/exa/enable")
    assert r.status_code == 200
    assert r.json()["enabled"] is True
    # Enabled but still unconnected without a key: honest, not faked.
    assert r.json()["connected"] is False
    assert "未连接" in r.json()["status_reason"]
    r = client.post("/plugins/exa/disable")
    assert r.json()["enabled"] is False
    # Unknown plugin -> 404 on every toggle.
    assert client.post("/plugins/nope/enable").status_code == 404
    assert client.post("/plugins/nope/disable").status_code == 404


def test_delete_unknown_is_404_and_delete_removes(client):
    assert client.delete("/plugins/nope").status_code == 404
    assert client.delete("/plugins/zotero").status_code == 200
    ids = [p["id"] for p in client.get("/plugins/").json()["plugins"]]
    assert "zotero" not in ids
    assert client.get("/plugins/zotero").status_code == 404


def test_disconnect_forgets_pasted_key(client, monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", FAKE_KEY)
    assert client.get("/plugins/exa").json()["connected"] is True
    # A pasted key (in-memory) is forgotten by disconnect; an env-var key
    # set by the deployer is deliberately left alone.
    store.set_key("exa", FAKE_KEY)
    r = client.post("/plugins/exa/disconnect")
    assert r.status_code == 200
    assert r.json()["connected"] is True  # env var still present
    monkeypatch.delenv("EXA_API_KEY")
    # With no env var and the pasted key cleared, it is unconnected.
    store.clear_key("exa")
    assert client.get("/plugins/exa").json()["connected"] is False


def test_disconnect_after_paste_without_deployer_env(client, monkeypatch):
    """Regression (independent check 2026-11-30): disconnect must really
    disconnect. set_key() mirrors a pasted key into os.environ so the
    adapters pick it up; the old clear_key() only popped _KEY_STORE,
    so the mirrored env var kept has_key() True and the plugin stayed
    "已连接" after disconnect. Covered here end-to-end (paste, then
    disconnect via the endpoint, with no deployer env var at all)."""
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    assert client.get("/plugins/exa").json()["connected"] is False
    r = client.post("/plugins/", json={"builtin_id": "exa", "api_key": FAKE_KEY})
    assert r.status_code in (200, 201)
    assert r.json()["connected"] is True
    r = client.post("/plugins/exa/disconnect")
    assert r.status_code == 200
    assert r.json()["connected"] is False
    assert r.json()["has_key"] is False
    assert client.get("/plugins/exa").json()["connected"] is False
    # The adapter must no longer see the key either.
    assert os.environ.get("EXA_API_KEY") is None


def test_disconnect_restores_deployer_key(client, monkeypatch):
    """Paste over a deployer-set key, then disconnect: the deployer's
    original value comes back (not deleted), so the plugin stays
    connected on the deployer's key — disconnect only forgets the paste."""
    monkeypatch.setenv("EXA_API_KEY", "deployer-key-not-real")
    store.set_key("exa", FAKE_KEY)
    assert os.environ["EXA_API_KEY"] == FAKE_KEY
    r = client.post("/plugins/exa/disconnect")
    assert r.status_code == 200
    assert r.json()["connected"] is True
    assert os.environ["EXA_API_KEY"] == "deployer-key-not-real"


def test_obsidian_vault_config_connects_it(client):
    r = client.post("/plugins/obsidian/config",
                    json={"config": {"vault": "我的笔记库"}})
    assert r.status_code == 200
    assert r.json()["connected"] is True
    assert "我的笔记库" in r.json()["status_reason"]
    # Unknown config keys are dropped, not stored.
    r = client.post("/plugins/obsidian/config",
                    json={"config": {"vault": "库", "api_key": "x"}})
    assert r.json()["config"] == {"vault": "库"}
    assert client.post("/plugins/nope/config",
                       json={"config": {}}).status_code == 404


# --- 8. Persistence: restart restores state from plugin_records ---

def test_state_survives_backend_restart(client):
    """Regression (plugin fix round 2026-11-30): installed state used to
    live in process memory only, so a backend restart reset everything
    to the three builtins, disabled, no config. Now enable + config +
    a custom plugin survive a restart, simulated here by dropping the
    in-memory cache and re-reading the same database file."""
    assert client.post("/plugins/exa/enable").json()["enabled"] is True
    assert client.post("/plugins/obsidian/config",
                       json={"config": {"vault": "我的笔记库"}}).json()["connected"] is True
    r = client.post("/plugins/", json={"name": "自备搜索", "type": "search",
                                       "entry_url": "https://example.org"})
    assert r.status_code == 201
    store.reload_from_db()
    plugins = client.get("/plugins/").json()["plugins"]
    by_id = {p["id"]: p for p in plugins}
    assert len(plugins) == 4
    assert by_id["exa"]["enabled"] is True
    assert by_id["obsidian"]["config"] == {"vault": "我的笔记库"}
    assert by_id["obsidian"]["connected"] is True
    # A Chinese name has no ASCII letters, so the id is a generated
    # "custom-<hex>" slug: assert on the name, not the id.
    assert any(p["name"] == "自备搜索" for p in plugins)


def test_delete_survives_backend_restart(client):
    assert client.delete("/plugins/zotero").status_code == 200
    store.reload_from_db()
    ids = [p["id"] for p in client.get("/plugins/").json()["plugins"]]
    assert "zotero" not in ids
    assert len(ids) == 2
    # And reinstall still works after the reload.
    assert client.post("/plugins/", json={"builtin_id": "zotero"}).status_code == 201
    store.reload_from_db()
    assert "zotero" in [p["id"] for p in client.get("/plugins/").json()["plugins"]]


def test_reset_clears_table_and_reseeds_three_builtins(client):
    client.post("/plugins/", json={"name": "自备搜索", "type": "search",
                                   "entry_url": "https://example.org"})
    client.post("/plugins/exa/enable")
    assert len(client.get("/plugins/").json()["plugins"]) == 4
    store.reset_plugin_store()
    plugins = client.get("/plugins/").json()["plugins"]
    assert [p["id"] for p in plugins] == ["exa", "obsidian", "zotero"]
    assert all(p["enabled"] is False for p in plugins)


def test_pasted_key_is_never_written_to_the_table(client):
    """A pasted key lives in process memory only: after disconnect +
    reload, the plugin is unconnected, and no row in plugin_records
    contains the key value (nor is there any key column to hold it)."""
    from sqlalchemy import inspect as sa_inspect
    r = client.post("/plugins/", json={"builtin_id": "exa", "api_key": FAKE_KEY})
    assert r.status_code in (200, 201)
    assert r.json()["connected"] is True
    assert client.post("/plugins/exa/disconnect").status_code == 200
    store.reload_from_db()
    assert client.get("/plugins/exa").json()["connected"] is False
    engine = store._get_engine()
    columns = [c["name"] for c in sa_inspect(engine).get_columns("plugin_records")]
    # No column holds a key value: `key_env_var` is only the env-var NAME
    # and `requires_key` only a bool — neither is a secret.
    assert not {"api_key", "key", "secret", "api_key_value"} & set(columns)
    with engine.connect() as conn:
        rows = conn.exec_driver_sql("SELECT * FROM plugin_records").fetchall()
    assert FAKE_KEY not in str(rows)


def test_delete_all_then_reload_stays_empty(client):
    """A user who deletes every plugin must not get them reseeded on
    the next load: an empty table after explicit deletes is a real
    state, not first boot."""
    for pid in ("exa", "obsidian", "zotero"):
        assert client.delete(f"/plugins/{pid}").status_code == 200
    assert client.get("/plugins/").json()["plugins"] == []
    store.reload_from_db()
    assert client.get("/plugins/").json()["plugins"] == []

class _FakeResp:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


def test_exa_search_without_key_reports_not_connected():
    with pytest.raises(PluginNotConnectedError, match="未连接"):
        exa.search("EEG decoding")


def test_exa_search_posts_with_x_api_key_header(monkeypatch):
    seen = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        seen.update(url=url, json=json, headers=headers)
        return _FakeResp(200, {"results": [{"title": "t", "url": "https://x.org/1"}]})

    monkeypatch.setattr(exa.httpx, "post", fake_post)
    out = exa.search("EEG", num_results=3, api_key=FAKE_KEY)
    assert out["results"][0]["title"] == "t"
    assert seen["url"] == "https://api.exa.ai/search"
    assert seen["headers"]["x-api-key"] == FAKE_KEY
    assert seen["json"]["query"] == "EEG"


def test_exa_contents_and_error_mapping(monkeypatch):
    monkeypatch.setattr(exa.httpx, "post",
                        lambda *a, **k: _FakeResp(200, {"results": [{"text": "全文"}]}))
    out = exa.get_contents(["https://x.org/1"], api_key=FAKE_KEY)
    assert out["results"][0]["text"] == "全文"
    monkeypatch.setattr(exa.httpx, "post", lambda *a, **k: _FakeResp(401))
    with pytest.raises(PluginError, match="API Key 无效"):
        exa.search("EEG", api_key=FAKE_KEY)
    monkeypatch.setattr(exa.httpx, "post", lambda *a, **k: _FakeResp(429))
    with pytest.raises(PluginError, match="额度"):
        exa.search("EEG", api_key=FAKE_KEY)


# --- 6. Obsidian adapter (pure URL building, no network) ---

def test_obsidian_export_needs_vault():
    with pytest.raises(PluginNotConnectedError, match="vault"):
        obsidian.export_note("标题", "内容", vault=None)
    with pytest.raises(PluginNotConnectedError, match="vault"):
        obsidian.export_note("标题", "内容", vault="  ")


def test_obsidian_export_builds_obsidian_url():
    out = obsidian.export_note("EEG 解读", "要点一", vault="我的笔记库")
    assert out["url"].startswith("obsidian://new?")
    assert "vault" in out["url"] and "ScholarFeed" in out["file"]
    assert out["file"].endswith(".md")
    assert obsidian.open_note_url("ScholarFeed/EEG 解读.md",
                                  vault="我的笔记库").startswith("obsidian://open?")


# --- 7. Zotero adapter (mocked httpx) ---

def test_zotero_save_without_key_reports_not_connected():
    with pytest.raises(PluginNotConnectedError, match="未连接"):
        zotero.save_item("Some paper", user_id="123")


def test_zotero_save_without_user_id_reports_it(monkeypatch):
    monkeypatch.setenv("ZOTERO_API_KEY", FAKE_KEY)
    with pytest.raises(PluginError, match="用户 ID"):
        zotero.save_item("Some paper")


def test_zotero_save_posts_to_user_library(monkeypatch):
    seen = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        seen.update(url=url, json=json, headers=headers)
        return _FakeResp(200, {"successful": {"0": {"key": "ABC123"}}, "failed": {}})

    monkeypatch.setattr(zotero.httpx, "post", fake_post)
    out = zotero.save_item("Some paper", doi="10.1000/xyz",
                           api_key=FAKE_KEY, user_id="123")
    assert out["successful"]["0"]["key"] == "ABC123"
    assert seen["url"] == "https://api.zotero.org/users/123/items"
    assert seen["headers"]["Zotero-API-Key"] == FAKE_KEY
    assert seen["json"][0]["DOI"] == "10.1000/xyz"
