"""Plugin store: the user's installed plugins + their state.

Installed state is durable: one row per plugin in the ``plugin_records``
table (``models.PluginRecord``), in the same database as everything else
(``settings.database_url``; SQLite by default, Postgres when deployed).
Every install / enable / disable / delete / config change writes through
to the table immediately, and the in-memory dict below is only a cache
reloaded from the table on first use — restarting the backend restores
the installed list, enabled flags, custom plugins and non-secret config
instead of resetting to the three builtins, disabled.

Keys are NEVER persisted to disk and NEVER returned by any endpoint:
- a deployer sets the real key as an environment variable
  (``EXA_API_KEY`` / ``ZOTERO_API_KEY``) — that is the durable path;
- a key pasted into the settings UI is kept only in this process's
  memory (``_KEY_STORE``) and mirrored into ``os.environ`` so the
  adapters, which read the env var, pick it up. It is lost on restart,
  and the table has no key column at all (see ``PluginRecord``).
``GET /plugins`` reports only ``has_key`` (bool), never the value.

Testing: ``configure_database(url)`` points the store at a throwaway
SQLite file (the test fixture does this per test); ``reset_plugin_store()``
clears the table and reseeds the three builtins; ``reload_from_db()``
drops the in-memory cache and re-reads the table, which is how the
restart-restore tests simulate a backend restart without a new process.
"""
from __future__ import annotations

import logging
import os
import re
import uuid
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import PluginRecord
from plugins.registry import builtin_by_id, load_registry

# The app database URL when it can be read (same DB as every other
# table, so `create_all` in api/deps.py creates plugin_records too).
# Falls back to a SQLite file next to this module when the app config
# cannot be imported (e.g. a bare `plugins.store` import outside the app).
try:
    from api.config import settings as _app_settings
    _DEFAULT_DB_URL = _app_settings.database_url
except Exception:  # pragma: no cover - config import is expected to work in-app
    # Fallback for a bare `plugins.store` import outside the app. This
    # silently splits plugin state into a second database (the app's
    # tables live wherever `settings.database_url` points), so it must
    # never happen in a real deployment — the warning below is the only
    # signal. If you see it in production logs, the app config import
    # is broken; fix that instead of relying on this file.
    logger = logging.getLogger(__name__)
    logger.warning(
        "plugins.store: could not import api.config; falling back to a "
        "local plugin_records.db next to this module. Plugin state will "
        "NOT be shared with the app database.")
    _DEFAULT_DB_URL = (
        "sqlite:///" + os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "plugin_records.db")
    )

# In-memory cache of installed plugins: id -> record dict (registry fields +
# "enabled", "is_builtin", "config"). Module-level so the router and the
# tests share one store; tests call reset_plugin_store() between cases.
_INSTALLED: dict[str, dict] = {}
# True once the cache has been loaded from the table. A plain
# `if not _INSTALLED` check would be wrong: a user who deleted every
# plugin has a legitimately empty cache, which must not reseed.
_LOADED = False
# In-memory pasted keys: plugin id -> key value. Never serialised.
_KEY_STORE: dict[str, str] = {}
# Env vars mirrored by set_key() (env-var name -> value that was there
# before the mirror, None when the var was absent). Disconnect must
# restore exactly that: a pasted key must not survive as a mirrored
# env var (otherwise has_key() stays True and "断开" does nothing),
# and a deployer-set value overwritten by a paste must come back.
# Without this record clear_key() cannot tell the two apart.
_MIRRORED_ENV: dict[str, str | None] = {}

# Test hook / env override for the database URL. ``None`` means "use the
# default". ``SCHOLARFEED_PLUGIN_DATABASE_URL`` lets a deploy point the
# plugin table at a different database without touching the app config.
_DB_URL_OVERRIDE: str | None = os.environ.get("SCHOLARFEED_PLUGIN_DATABASE_URL")
_ENGINE = None
_ENGINE_URL: str | None = None


def _db_url() -> str:
    if _DB_URL_OVERRIDE is not None:
        return _DB_URL_OVERRIDE
    return _DEFAULT_DB_URL


def configure_database(url: str | None) -> None:
    """Point the store at another database URL (tests) or back to the
    default (``None``). Drops the cached engine and the in-memory cache,
    so the next access reloads from the new database."""
    global _DB_URL_OVERRIDE, _ENGINE, _ENGINE_URL, _LOADED
    _DB_URL_OVERRIDE = url
    if _ENGINE is not None:
        _ENGINE.dispose()
    _ENGINE = None
    _ENGINE_URL = None
    _INSTALLED.clear()
    _LOADED = False


def _get_engine():
    global _ENGINE, _ENGINE_URL
    url = _db_url()
    if _ENGINE is None or _ENGINE_URL != url:
        if _ENGINE is not None:
            _ENGINE.dispose()
        kwargs: dict = {}
        if url.startswith("sqlite:"):
            kwargs["connect_args"] = {"check_same_thread": False}
            if ":memory:" in url:
                from sqlalchemy.pool import StaticPool
                kwargs["poolclass"] = StaticPool
        _ENGINE = create_engine(url, pool_pre_ping=True, **kwargs)
        _ENGINE_URL = url
    return _ENGINE


@contextmanager
def _session():
    """A session with the plugin table ensured (idempotent: only this
    table, ``checkfirst=True`` — the full schema is api/deps.py's job)."""
    engine = _get_engine()
    PluginRecord.__table__.create(bind=engine, checkfirst=True)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _row_to_record(row: PluginRecord) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description or "",
        "type": row.plugin_type,
        "capabilities": list(row.capabilities or []),
        "auth": row.auth,
        "entry_url": row.entry_url or "",
        "requires_key": bool(row.requires_key),
        "key_env_var": row.key_env_var,
        "config_keys": list(row.config_keys or []),
        "config": dict(row.config or {}),
        "enabled": bool(row.enabled),
        "is_builtin": bool(row.is_builtin),
    }


def _upsert_record(rec: dict) -> None:
    """Write one cache record to the table (insert or update by id)."""
    row = PluginRecord(
        id=rec["id"],
        name=rec["name"],
        description=rec.get("description", ""),
        plugin_type=rec["type"],
        capabilities=list(rec.get("capabilities") or []),
        auth=rec.get("auth", "api_key"),
        entry_url=rec.get("entry_url", ""),
        requires_key=bool(rec.get("requires_key", False)),
        key_env_var=rec.get("key_env_var"),
        config_keys=list(rec.get("config_keys") or []),
        config=dict(rec.get("config") or {}),
        enabled=bool(rec.get("enabled", False)),
        is_builtin=bool(rec.get("is_builtin", False)),
    )
    with _session() as session:
        session.merge(row)


def _delete_row(plugin_id: str) -> None:
    with _session() as session:
        row = session.get(PluginRecord, plugin_id)
        if row is not None:
            session.delete(row)


def _clear_table() -> None:
    with _session() as session:
        session.query(PluginRecord).delete()


def _load_from_db() -> dict[str, dict]:
    """Read the whole table. A table that did not exist until just now
    means first boot: seed the three builtins and persist them, so the
    next boot reads them back. An existing-but-empty table is different
    — the user deleted every plugin — and must stay empty, never reseed."""
    from sqlalchemy import inspect as sa_inspect
    existed = sa_inspect(_get_engine()).has_table("plugin_records")
    with _session() as session:
        records = {row.id: _row_to_record(row)
                   for row in session.query(PluginRecord).all()}
    if not records and not existed:
        for entry in load_registry():
            records[entry["id"]] = _fresh_record(entry, is_builtin=True)
        for rec in records.values():
            _upsert_record(rec)
    return records


def reload_from_db() -> None:
    """Drop the in-memory cache and re-read the table. Tests use this to
    simulate a backend restart (same database file, fresh process state);
    the router never calls it at runtime."""
    global _LOADED
    _INSTALLED.clear()
    _LOADED = False
    _ensure_loaded()


def _unmirror_env(env_var: str) -> None:
    """Undo one set_key() mirror: restore the pre-mirror value, or
    delete the var when it did not exist before the paste."""
    if env_var not in _MIRRORED_ENV:
        return
    previous = _MIRRORED_ENV.pop(env_var)
    if previous is None:
        os.environ.pop(env_var, None)
    else:
        os.environ[env_var] = previous


def _fresh_record(entry: dict, *, is_builtin: bool) -> dict:
    return {
        "id": entry["id"],
        "name": entry["name"],
        "description": entry.get("description", ""),
        "type": entry["type"],
        "capabilities": list(entry.get("capabilities") or []),
        "auth": entry.get("auth", "api_key"),
        "entry_url": entry.get("entry_url", ""),
        "requires_key": bool(entry.get("requires_key", False)),
        "key_env_var": entry.get("key_env_var"),
        "config_keys": list(entry.get("config_keys") or []),
        "config": {},
        "enabled": False,
        "is_builtin": is_builtin,
    }


def reset_plugin_store() -> None:
    """Restore the store to its fresh-install state: the three builtins,
    installed but disabled, no keys, no config. Clears the table and
    reseeds it (persisted, not just in-memory). Tests use this; the
    router never calls it at runtime."""
    global _LOADED
    _INSTALLED.clear()
    _KEY_STORE.clear()
    for env_var in list(_MIRRORED_ENV):
        _unmirror_env(env_var)
    _clear_table()
    for entry in load_registry():
        rec = _fresh_record(entry, is_builtin=True)
        _INSTALLED[entry["id"]] = rec
        _upsert_record(rec)
    _LOADED = True


def _ensure_loaded() -> None:
    global _LOADED
    if not _LOADED:
        _INSTALLED.update(_load_from_db())
        _LOADED = True


def list_plugins() -> list[dict]:
    _ensure_loaded()
    return [dict(rec) for rec in _INSTALLED.values()]


def get_plugin(plugin_id: str) -> dict | None:
    _ensure_loaded()
    rec = _INSTALLED.get(plugin_id)
    return dict(rec) if rec is not None else None


def install_builtin(plugin_id: str) -> dict | None:
    """Install one builtin catalogue entry. Returns None when the id is
    not in the catalogue; the record when installed (or already there)."""
    _ensure_loaded()
    if plugin_id in _INSTALLED:
        return dict(_INSTALLED[plugin_id])
    entry = builtin_by_id(plugin_id)
    if entry is None:
        return None
    _INSTALLED[plugin_id] = _fresh_record(entry, is_builtin=True)
    _upsert_record(_INSTALLED[plugin_id])
    return dict(_INSTALLED[plugin_id])


def add_custom(*, plugin_id: str, name: str, plugin_type: str,
               entry_url: str, description: str = "",
               capabilities: list[str] | None = None,
               auth: str = "api_key") -> dict:
    """Add a user-defined plugin. No arbitrary code is ever executed for
    it: a custom plugin is only a name + type + entry address (+ optional
    key) in the same record shape as the builtins."""
    _ensure_loaded()
    slug = re.sub(r"[^a-z0-9]+", "-", plugin_id.strip().lower()).strip("-")
    if not slug:
        # Names with no ASCII letters (e.g. a Chinese name) slug to
        # empty: fall back to a stable-looking generated id.
        slug = f"custom-{uuid.uuid4().hex[:8]}"
    if slug in _INSTALLED:
        raise KeyError(f"插件 {slug!r} 已存在")
    # Same display name counts as the same plugin: a second add with a
    # Chinese name would otherwise mint a fresh random id each time and
    # never hit the id check above.
    if any(r["name"].strip().casefold() == name.strip().casefold()
           for r in _INSTALLED.values()):
        raise KeyError(f"插件 {name!r} 已存在")
    entry = {
        "id": slug, "name": name, "description": description,
        "type": plugin_type, "capabilities": capabilities or [],
        "auth": auth, "entry_url": entry_url,
        "requires_key": auth == "api_key", "key_env_var": None,
        "config_keys": [],
    }
    _INSTALLED[slug] = _fresh_record(entry, is_builtin=False)
    _upsert_record(_INSTALLED[slug])
    return dict(_INSTALLED[slug])


def _clear_mirrored_key(plugin_id: str, env_var: str | None) -> None:
    """Force the mirrored key out of os.environ on disconnect / delete.

    The recorded pre-mirror value is restored when one was recorded
    (:func:`_unmirror_env`); when the mirror record itself is missing
    (e.g. the store was reloaded from the DB after the paste), a key
    still sitting in the env var under the pasted value is removed
    outright — a pasted key must never survive a disconnect as a
    leftover env var."""
    key = _KEY_STORE.pop(plugin_id, None)
    if not env_var:
        return
    if env_var in _MIRRORED_ENV:
        _unmirror_env(env_var)
    elif key is not None and os.environ.get(env_var) == key:
        os.environ.pop(env_var, None)


def remove_plugin(plugin_id: str) -> bool:
    """Delete an installed plugin (builtin or custom) and forget any
    key/config stored for it. Returns False when it was not installed."""
    _ensure_loaded()
    if plugin_id not in _INSTALLED:
        return False
    rec = _INSTALLED[plugin_id]
    env_var = rec.get("key_env_var")
    del _INSTALLED[plugin_id]
    _delete_row(plugin_id)
    _clear_mirrored_key(plugin_id, env_var)
    return True


def set_enabled(plugin_id: str, enabled: bool) -> dict | None:
    _ensure_loaded()
    rec = _INSTALLED.get(plugin_id)
    if rec is None:
        return None
    rec["enabled"] = bool(enabled)
    _upsert_record(rec)
    return dict(rec)


def set_key(plugin_id: str, api_key: str) -> None:
    """Store a pasted key in process memory only (see module docstring).
    Also mirrors it into os.environ under the builtin's env-var name so
    the adapter picks it up; the value is never written to disk.
    A blank / whitespace-only key is rejected (ValueError): storing it
    would make has_key() report True for a key that authenticates
    nothing, and the card would claim 已连接."""
    _ensure_loaded()
    rec = _INSTALLED.get(plugin_id)
    if rec is None:
        raise KeyError(f"插件 {plugin_id!r} 未安装")
    key = (api_key or "").strip()
    if not key:
        raise ValueError("API Key 不能为空")
    _KEY_STORE[plugin_id] = key
    if rec.get("key_env_var"):
        env_var = rec["key_env_var"]
        if env_var not in _MIRRORED_ENV:
            _MIRRORED_ENV[env_var] = os.environ.get(env_var)
        os.environ[env_var] = key


def clear_key(plugin_id: str) -> bool:
    """Forget the stored key (disconnect). Returns False when the plugin
    is not installed. An env var set by the deployer outside this process
    is left alone — only a key pasted in-app is cleared here. That
    distinction is why set_key() records the pre-mirror value: when the
    pasted key was mirrored into os.environ, disconnect restores the
    previous value (or deletes the var when there was none), so the
    plugin really becomes unconnected instead of staying connected
    through the leftover mirror."""
    _ensure_loaded()
    if plugin_id not in _INSTALLED:
        return False
    env_var = _INSTALLED[plugin_id].get("key_env_var")
    _clear_mirrored_key(plugin_id, env_var)
    return True


def has_key(plugin_id: str) -> bool:
    """True when a key is available: pasted in-app, or set as an env var
    by the deployer. The value itself is never exposed. A blank stored
    or env value does not count — it authenticates nothing."""
    _ensure_loaded()
    rec = _INSTALLED.get(plugin_id)
    if rec is None:
        return False
    if plugin_id in _KEY_STORE:
        return bool(_KEY_STORE[plugin_id].strip())
    env_var = rec.get("key_env_var")
    return bool(env_var and (os.environ.get(env_var) or "").strip())


def set_config(plugin_id: str, config: dict) -> dict | None:
    """Store non-secret config (e.g. Obsidian vault name, Zotero user id).
    Unknown keys are dropped: only the catalogue's config_keys are kept."""
    _ensure_loaded()
    rec = _INSTALLED.get(plugin_id)
    if rec is None:
        return None
    allowed = set(rec.get("config_keys") or [])
    rec["config"] = {k: str(v) for k, v in (config or {}).items()
                     if k in allowed and str(v).strip()}
    _upsert_record(rec)
    return dict(rec)


def connection_status(rec: dict) -> tuple[bool, str, str]:
    """(connected, status, reason) for one installed record.

    - api_key plugins: connected iff a key is available; otherwise the
      reason says so in Chinese and the plugin must not pretend to work.
    - url_scheme plugins (Obsidian): connected iff a vault is configured.
    - anything else: connected (no credential is needed to call it).
    ``enabled`` is reported separately: a plugin can be enabled but
    unconnected (it will fail loudly with the reason below), or
    connected but disabled (installed, credential present, not in use).
    """
    auth = rec.get("auth")
    if auth == "api_key" or rec.get("requires_key"):
        if has_key(rec["id"]):
            return True, "connected", "已连接"
        return False, "not_connected", "未连接：未配置 API Key，请在插件设置里粘贴你的 Key（Key 只存在后端环境变量或安全存储中，不会回显）"
    if auth == "url_scheme":
        vault = (rec.get("config") or {}).get("vault", "")
        if vault:
            return True, "connected", f"已连接：vault 为 {vault}"
        return False, "not_connected", "未连接：未配置 Obsidian vault，请在插件设置里填写 vault 名称"
    return True, "connected", "已连接：无需凭证"


def public_record(rec: dict) -> dict:
    """The GET /plugins shape. Contains ``has_key`` (bool) but never the
    key value, and never any secret."""
    connected, status, reason = connection_status(rec)
    return {
        "id": rec["id"],
        "name": rec["name"],
        "description": rec.get("description", ""),
        "type": rec["type"],
        "capabilities": list(rec.get("capabilities") or []),
        "auth": rec.get("auth", "api_key"),
        "entry_url": rec.get("entry_url", ""),
        "requires_key": bool(rec.get("requires_key", False)),
        "key_env_var": rec.get("key_env_var"),
        "config_keys": list(rec.get("config_keys") or []),
        "config": dict(rec.get("config") or {}),
        "enabled": bool(rec.get("enabled", False)),
        "is_builtin": bool(rec.get("is_builtin", False)),
        "connected": connected,
        "connection_status": status,
        "status_reason": reason,
        "has_key": has_key(rec["id"]),
    }
