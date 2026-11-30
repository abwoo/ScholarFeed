"""Zotero adapter: save a paper / citation into the user's Zotero library.

Auth: the user's own Zotero API key (created at zotero.org/settings/keys,
stored in the Keychain / backend env var ``ZOTERO_API_KEY``), sent as the
``Zotero-API-Key`` header. A library owner id is also required
(``ZOTERO_USER_ID`` env var, or the ``user_id`` config on the plugin):
the Web API addresses libraries as /users/{user_id}/items. Without a key
every call raises PluginNotConnectedError in Chinese; without a user id
it raises PluginError saying so — never a silent no-op. All network
calls go through ``httpx.post`` so tests can monkeypatch it.
"""
from __future__ import annotations

import os

import httpx

from plugins.errors import PluginError, PluginNotConnectedError

BASE_URL = "https://api.zotero.org"
KEY_ENV_VAR = "ZOTERO_API_KEY"
USER_ID_ENV_VAR = "ZOTERO_USER_ID"


def _api_key(api_key: str | None) -> str:
    key = (api_key or os.environ.get(KEY_ENV_VAR) or "").strip()
    if not key:
        raise PluginNotConnectedError(
            "未连接：未配置 Zotero API Key。请先到 zotero.org/settings/keys "
            "创建一个 Key，再粘贴到 ScholarFeed 的插件设置里。")
    return key


def _user_id(user_id: str | int | None) -> str:
    uid = str(user_id or os.environ.get(USER_ID_ENV_VAR) or "").strip()
    if not uid:
        raise PluginError(
            "Zotero 保存失败：未配置 Zotero 用户 ID。请在插件设置里填写 "
            "你的 Zotero user ID（zotero.org/settings/keys 页面可见）。")
    return uid


def save_item(title: str, *, creators: list[dict] | None = None,
              doi: str | None = None, url: str | None = None,
              item_type: str = "journalArticle",
              api_key: str | None = None,
              user_id: str | int | None = None) -> dict:
    """POST /users/{user_id}/items with one journalArticle item.

    Returns the parsed Zotero response (``successful`` / ``failed``).
    ``creators`` are Zotero creator dicts, e.g.
    [{"creatorType": "author", "firstName": "Ada", "lastName": "Lovelace"}].
    """
    if not (title or "").strip():
        raise PluginError("Zotero 保存失败：标题为空")
    key = _api_key(api_key)
    uid = _user_id(user_id)
    item: dict = {"itemType": item_type, "title": title.strip(),
                  "creators": creators or []}
    if doi:
        item["DOI"] = doi
    if url:
        item["url"] = url
    try:
        resp = httpx.post(f"{BASE_URL}/users/{uid}/items",
                          json=[item],
                          headers={"Zotero-API-Key": key,
                                   "Content-Type": "application/json"},
                          timeout=30)
    except httpx.HTTPError as e:
        raise PluginError(f"Zotero 请求失败：网络错误（{e}）") from e
    if resp.status_code == 401:
        raise PluginError("Zotero 请求失败：API Key 无效（401），请检查后重新粘贴")
    if resp.status_code == 403:
        raise PluginError("Zotero 请求失败：该 Key 没有写入此文库的权限（403）")
    if resp.status_code >= 400:
        raise PluginError(f"Zotero 请求失败：HTTP {resp.status_code}")
    try:
        return resp.json()
    except ValueError as e:
        raise PluginError("Zotero 请求失败：返回内容不是合法 JSON") from e
