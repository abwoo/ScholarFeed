"""Zotero two-way sync routes (Group B, 2026-11-30).

Mounted under the plugins prefix by the upper layer (see the handoff
report for the exact ``include_router`` lines — this file must NOT be
registered by editing ``main.py`` here): the routes below are relative
to ``/plugins`` (and ``/api/v1/plugins``), i.e. POST /plugins/zotero/pull.

- GET  /plugins/zotero/status — connection status (200 always; the
  body says connected or not, never a 404).
- POST /plugins/zotero/pull — pull library entries via the Zotero Web
  API (``plugins/zotero.py::fetch_items``). Body {"collection"?,
  "since"?, "limit"?, "local_items"?}. Returns {"items": [{title,
  authors, year, doi, url, key, updated_at, collection}], "count",
  "conflicts"}. When ``local_items`` are supplied, conflicts are
  computed with last-writer-wins on ``updated_at`` (see
  ``detect_conflicts``): the response lists every conflict with its
  winner — nothing is silently overwritten on either side.
- POST /plugins/zotero/push — push selected local papers (title /
  authors / year / doi / url / abstract / notes) to the Zotero
  library. Returns {"pushed", "failed"} from Zotero's own response.

No key → HTTP 502 with a Chinese reason telling the user to go to
设置 → 插件 → Zotero to paste a key (never 404: the route exists,
the plugin is what is missing). Keys are never accepted, logged or
returned here: the adapter reads them from the environment / process
memory only (see ``plugins/store.py``).
"""
from __future__ import annotations

from typing import Any

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from plugins import store
from plugins import zotero as zotero_plugin
from plugins.errors import (PluginError, PluginNotConnectedError,
                            plugin_error_detail, plugin_http_status)

logger = logging.getLogger(__name__)

router = APIRouter()

ZOTERO_SETUP_HINT = ("请到 设置 → 插件 → Zotero 接入你的 API Key"
                     "（在 zotero.org/settings/keys 创建，免费可用），"
                     "并填写你的 Zotero 用户 ID。")


class ZoteroPullBody(BaseModel):
    collection: str | None = None
    since: str | None = None
    limit: int = 25
    # Local copies (same shape as the returned items) for conflict
    # detection: when supplied, the response carries "conflicts".
    local_items: list[dict] = Field(default_factory=list)


class ZoteroPushPaper(BaseModel):
    title: str = ""
    authors: list[Any] = Field(default_factory=list)
    year: int | None = None
    doi: str | None = None
    url: str | None = None
    abstract: str | None = None
    notes: str | None = None
    updated_at: str | None = None


class ZoteroPushBody(BaseModel):
    papers: list[ZoteroPushPaper] = Field(default_factory=list)


def _zotero_user_id() -> str | None:
    rec = store.get_plugin("zotero")
    if rec is None:
        return None
    return (rec.get("config") or {}).get("user_id") or None


@router.get("/zotero/status")
def zotero_status():
    """Connection status for the Library Zotero page. Always 200: the
    body carries ``connected`` + a Chinese reason; a missing key or
    user id is a state, not an error."""
    has_key = store.has_key("zotero")
    user_id = _zotero_user_id()
    if not has_key:
        return {"connected": False, "has_key": False,
                "user_id_configured": bool(user_id),
                "reason": "未连接：未配置 Zotero API Key。" + ZOTERO_SETUP_HINT}
    if not user_id:
        return {"connected": False, "has_key": True,
                "user_id_configured": False,
                "reason": "未连接：未配置 Zotero 用户 ID。请在插件设置里填写"
                          "你的 Zotero user ID（zotero.org/settings/keys 页面可见）。"}
    return {"connected": True, "has_key": True,
            "user_id_configured": True, "reason": "已连接"}


@router.post("/zotero/pull")
def zotero_pull(body: ZoteroPullBody):
    """Pull library entries, newest first. ``local_items`` (optional)
    triggers conflict detection against the fetched items."""
    try:
        items = zotero_plugin.fetch_items(
            collection=body.collection, since=body.since,
            limit=body.limit, user_id=_zotero_user_id())
    except PluginNotConnectedError as e:
        raise HTTPException(status_code=502,
                            detail=str(e) + " " + ZOTERO_SETUP_HINT) from e
    except PluginError as e:
        logger.warning("Zotero 拉取失败：%s", type(e).__name__)
        raise HTTPException(
            status_code=plugin_http_status(e),
            detail=plugin_error_detail(e, key_hint=ZOTERO_SETUP_HINT)) from e
    conflicts = []
    if body.local_items:
        conflicts = zotero_plugin.detect_conflicts(body.local_items, items)
    return {"items": items, "count": len(items), "conflicts": conflicts}


@router.post("/zotero/push")
def zotero_push(body: ZoteroPushBody):
    """Push the selected local papers to the Zotero library."""
    if not body.papers:
        raise HTTPException(status_code=400, detail="Zotero 推送失败：未选中任何论文")
    papers = [p.model_dump() for p in body.papers]
    try:
        result = zotero_plugin.push_items(papers, user_id=_zotero_user_id())
    except PluginNotConnectedError as e:
        raise HTTPException(status_code=502,
                            detail=str(e) + " " + ZOTERO_SETUP_HINT) from e
    except PluginError as e:
        logger.warning("Zotero 推送失败：%s", type(e).__name__)
        raise HTTPException(
            status_code=plugin_http_status(e),
            detail=plugin_error_detail(e, key_hint=ZOTERO_SETUP_HINT)) from e
    successful = (result or {}).get("successful") or {}
    failed = (result or {}).get("failed") or {}
    return {"pushed": len(successful), "failed": failed,
            "successful": successful}
