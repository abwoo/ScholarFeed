"""Plugin registry: loads the catalogue from registry.json (data file).

Field names are the shared contract with iOS (iOS/Core/Plugins.json):
``id, name, description, type, capabilities, auth, entry_url,
requires_key, key_env_var, config_keys``. Add a plugin by adding a JSON
record — no code change — and the API + iOS list pick it up.
"""
from __future__ import annotations

import json
import pathlib

_REGISTRY_PATH = pathlib.Path(__file__).resolve().parent / "registry.json"


def load_registry(path: pathlib.Path | str | None = None) -> list[dict]:
    """Return the builtin plugin catalogue as a list of dicts.

    Raises FileNotFoundError / ValueError when the data file is missing
    or malformed — a broken catalogue must fail loudly at startup,
    never silently yield an empty plugin list.
    """
    p = pathlib.Path(path) if path is not None else _REGISTRY_PATH
    data = json.loads(p.read_text(encoding="utf-8"))
    plugins = data.get("plugins")
    if not isinstance(plugins, list):
        raise ValueError(f"plugin registry {p} has no 'plugins' list")
    for entry in plugins:
        for field in ("id", "name", "description", "type", "capabilities",
                      "auth", "entry_url"):
            if field not in entry:
                raise ValueError(f"plugin registry entry {entry.get('id')!r} "
                                 f"is missing field {field!r}")
    return plugins


def builtin_by_id(plugin_id: str) -> dict | None:
    for entry in load_registry():
        if entry["id"] == plugin_id:
            return entry
    return None
