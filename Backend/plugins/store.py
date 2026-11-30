"""Plugin store: the user's installed plugins + their state.

Installed state is in-memory only (a dict on this module). That is a
deliberate scope choice for this pass: the plugin list is small, user
configuration, and the backend has no plugin table yet — persisting it
would need a migration the other groups own. Restarting the backend
resets installed plugins to the three builtins, disabled, with no keys.

Keys are NEVER persisted to disk and NEVER returned by any endpoint:
- a deployer sets the real key as an environment variable
  (``EXA_API_KEY`` / ``ZOTERO_API_KEY``) — that is the durable path;
- a key pasted into the settings UI is kept only in this process's
  memory (``_KEY_STORE``) and mirrored into ``os.environ`` so the
  adapters, which read the env var, pick it up. It is lost on restart.
``GET /plugins`` reports only ``has_key`` (bool), never the value.
"""
from __future__ import annotations

import os
import re
import uuid

from plugins.registry import builtin_by_id, load_registry

# In-memory installed plugins: id -> record dict (registry fields +
# "enabled", "is_builtin", "config"). Module-level so the router and the
# tests share one store; tests call reset_plugin_store() between cases.
_INSTALLED: dict[str, dict] = {}
# In-memory pasted keys: plugin id -> key value. Never serialised.
_KEY_STORE: dict[str, str] = {}
# Env vars mirrored by set_key() (env-var name -> value that was there
# before the mirror, None when the var was absent). Disconnect must
# restore exactly that: a pasted key must not survive as a mirrored
# env var (otherwise has_key() stays True and "断开" does nothing),
# and a deployer-set value overwritten by a paste must come back.
# Without this record clear_key() cannot tell the two apart.
_MIRRORED_ENV: dict[str, str | None] = {}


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
    installed but disabled, no keys, no config. Tests use this; the
    router never calls it at runtime."""
    _INSTALLED.clear()
    _KEY_STORE.clear()
    for env_var in list(_MIRRORED_ENV):
        _unmirror_env(env_var)
    for entry in load_registry():
        _INSTALLED[entry["id"]] = _fresh_record(entry, is_builtin=True)


def _ensure_loaded() -> None:
    if not _INSTALLED:
        reset_plugin_store()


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
    return dict(_INSTALLED[slug])


def remove_plugin(plugin_id: str) -> bool:
    """Delete an installed plugin (builtin or custom) and forget any
    key/config stored for it. Returns False when it was not installed."""
    _ensure_loaded()
    if plugin_id not in _INSTALLED:
        return False
    rec = _INSTALLED[plugin_id]
    env_var = rec.get("key_env_var")
    del _INSTALLED[plugin_id]
    _KEY_STORE.pop(plugin_id, None)
    if env_var:
        _unmirror_env(env_var)
    return True


def set_enabled(plugin_id: str, enabled: bool) -> dict | None:
    _ensure_loaded()
    rec = _INSTALLED.get(plugin_id)
    if rec is None:
        return None
    rec["enabled"] = bool(enabled)
    return dict(rec)


def set_key(plugin_id: str, api_key: str) -> None:
    """Store a pasted key in process memory only (see module docstring).
    Also mirrors it into os.environ under the builtin's env-var name so
    the adapter picks it up; the value is never written to disk."""
    _ensure_loaded()
    rec = _INSTALLED.get(plugin_id)
    if rec is None:
        raise KeyError(f"插件 {plugin_id!r} 未安装")
    _KEY_STORE[plugin_id] = api_key
    if rec.get("key_env_var"):
        env_var = rec["key_env_var"]
        if env_var not in _MIRRORED_ENV:
            _MIRRORED_ENV[env_var] = os.environ.get(env_var)
        os.environ[env_var] = api_key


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
    _KEY_STORE.pop(plugin_id, None)
    env_var = _INSTALLED[plugin_id].get("key_env_var")
    if env_var:
        _unmirror_env(env_var)
    return True


def has_key(plugin_id: str) -> bool:
    """True when a key is available: pasted in-app, or set as an env var
    by the deployer. The value itself is never exposed."""
    _ensure_loaded()
    rec = _INSTALLED.get(plugin_id)
    if rec is None:
        return False
    if plugin_id in _KEY_STORE:
        return True
    env_var = rec.get("key_env_var")
    return bool(env_var and os.environ.get(env_var))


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
