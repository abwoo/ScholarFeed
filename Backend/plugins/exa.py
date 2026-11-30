"""Exa adapter: search + fetch full text via api.exa.ai.

Auth: ``x-api-key`` header. The key is the user's own, created at
https://dashboard.exa.ai/api-keys (free monthly allowance) and pasted
into the plugin settings UI; it is read here from the ``EXA_API_KEY``
environment variable (or passed explicitly by a caller that already
holds it). No key is hard-coded, and without one every call raises
PluginNotConnectedError with a Chinese reason instead of pretending
to work. All network calls go through ``httpx.post`` so tests can
monkeypatch it — no real Exa call is ever made in tests.
"""
from __future__ import annotations

import os

import httpx

from plugins.errors import PluginError, PluginNotConnectedError

BASE_URL = "https://api.exa.ai"
KEY_ENV_VAR = "EXA_API_KEY"


def _api_key(api_key: str | None) -> str:
    key = (api_key or os.environ.get(KEY_ENV_VAR) or "").strip()
    if not key:
        raise PluginNotConnectedError(
            "未连接：未配置 Exa API Key。请先到 dashboard.exa.ai/api-keys "
            "登录并创建一个 Key，再粘贴到 ScholarFeed 的插件设置里。")
    return key


def _post(path: str, payload: dict, api_key: str) -> dict:
    try:
        resp = httpx.post(f"{BASE_URL}{path}", json=payload,
                          headers={"x-api-key": api_key,
                                   "Content-Type": "application/json"},
                          timeout=30)
    except httpx.HTTPError as e:
        # Only a fixed Chinese reason leaves this module: the raw
        # exception can carry the request URL (with query) and headers.
        raise PluginError("Exa 请求失败：网络错误，请检查网络后重试") from e
    if resp.status_code == 401:
        raise PluginError("Exa 请求失败：API Key 无效（401），请检查后重新粘贴",
                          status=401)
    if resp.status_code == 429:
        raise PluginError("Exa 请求失败：免费额度已用完或请求过于频繁（429），请稍后再试",
                          status=429)
    if resp.status_code >= 400:
        raise PluginError(f"Exa 请求失败：HTTP {resp.status_code}",
                          status=resp.status_code)
    try:
        return resp.json()
    except ValueError as e:
        raise PluginError("Exa 请求失败：返回内容不是合法 JSON") from e


def search(query: str, num_results: int = 5, api_key: str | None = None,
           use_autoprompt: bool = True) -> dict:
    """POST /search: neural search over papers + web. Returns the raw
    Exa JSON (``results`` list with title/url/score/text)."""
    if not (query or "").strip():
        raise PluginError("Exa 搜索失败：查询内容为空")
    key = _api_key(api_key)
    return _post("/search", {"query": query.strip(),
                             "numResults": max(1, min(num_results, 25)),
                             "useAutoprompt": use_autoprompt}, key)


def get_contents(urls: list[str], api_key: str | None = None,
                 text: bool = True) -> dict:
    """POST /contents: fetch full text for the given URLs/ids. Returns
    the raw Exa JSON (``results`` list with url/title/text)."""
    if not urls:
        raise PluginError("Exa 抓取失败：未提供任何链接")
    key = _api_key(api_key)
    return _post("/contents", {"urls": list(urls), "text": text}, key)
