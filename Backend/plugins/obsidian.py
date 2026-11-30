"""Obsidian adapter: export a finished note into the user's vault.

No network, no key, no server: it builds an ``obsidian://`` URL the iOS
client opens (``open`` for an existing note, ``new`` to create one).
The vault name is user config (stored via POST /plugins/obsidian/config
or the iOS settings UI), never a default — without a vault the adapter
raises PluginNotConnectedError with a Chinese reason instead of
building a URL that would open the wrong place.
"""
from __future__ import annotations

import urllib.parse

from plugins.errors import PluginError, PluginNotConnectedError

SCHEME = "obsidian://"


def _vault(vault: str | None) -> str:
    name = (vault or "").strip()
    if not name:
        raise PluginNotConnectedError(
            "未连接：未配置 Obsidian vault。请在插件设置里填写你的 vault "
            "名称（Obsidian 左下角 vault 名），再导出笔记。")
    return name


def _slug(title: str) -> str:
    clean = "".join(c if c.isalnum() or c in (" ", "-", "_") else ""
                    for c in (title or "").strip())
    return " ".join(clean.split()) or "ScholarFeed 笔记"


def open_note_url(file: str, vault: str | None) -> str:
    """obsidian://open?vault=...&file=... — open an existing note."""
    name = _vault(vault)
    q = urllib.parse.urlencode({"vault": name, "file": file})
    return f"{SCHEME}open?{q}"


def export_note(title: str, body: str, vault: str | None,
                folder: str = "ScholarFeed") -> dict:
    """Build the obsidian://new URL that creates the note.

    Returns {"url", "vault", "file"} — the caller (iOS) opens the URL;
    the backend never writes into the user's vault itself. ``body`` is
    the already-written interpretation text; nothing is generated here.
    """
    name = _vault(vault)
    if not (body or "").strip():
        raise PluginError("导出失败：笔记内容为空")
    filename = f"{folder}/{_slug(title)}.md"
    q = urllib.parse.urlencode({"vault": name, "file": filename,
                                "content": body})
    return {"url": f"{SCHEME}new?{q}", "vault": name, "file": filename}
