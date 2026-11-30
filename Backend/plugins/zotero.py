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


def _check_status(resp: httpx.Response, action: str) -> None:
    if resp.status_code == 401:
        raise PluginError("Zotero 请求失败：API Key 无效（401），请检查后重新粘贴",
                          status=401)
    if resp.status_code == 403:
        raise PluginError(f"Zotero 请求失败：该 Key 没有{action}的权限（403）",
                          status=403)
    if resp.status_code == 404:
        raise PluginError("Zotero 请求失败：文库或条目不存在（404）",
                          status=404)
    if resp.status_code == 429:
        raise PluginError("Zotero 请求失败：请求过于频繁（429），请稍后重试",
                          status=429)
    if resp.status_code >= 400:
        raise PluginError(f"Zotero 请求失败：HTTP {resp.status_code}",
                          status=resp.status_code)


def _parse_updated_at(value: str | None):
    """Parse a Zotero dateModified / ISO timestamp to a datetime, or
    None when absent / unparseable. Never raises: an unparseable stamp
    is treated as unknown, never as a fabricated date."""
    if not value:
        return None
    from datetime import datetime
    text = value.strip()
    try:
        if text.endswith("Z"):
            return datetime.fromisoformat(text[:-1] + "+00:00")
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _creator_display_name(creator: dict) -> str:
    name = (creator or {}).get("name")
    if name:
        return str(name).strip()
    parts = [str(creator.get("firstName") or "").strip(),
             str(creator.get("lastName") or "").strip()]
    return " ".join(p for p in parts if p)


def _authors_to_creators(authors) -> list[dict]:
    """Accept author display names ("Ada Lovelace") or Zotero creator
    dicts and normalise to creator dicts. A single token becomes a
    lastName-only creator; nothing is invented beyond the split."""
    creators: list[dict] = []
    for author in authors or []:
        if isinstance(author, dict):
            first = str(author.get("firstName") or author.get("givenName") or "").strip()
            last = str(author.get("lastName") or author.get("familyName") or "").strip()
            if not first and not last:
                continue
            creators.append({"creatorType": "author",
                             "firstName": first, "lastName": last})
            continue
        name = str(author or "").strip()
        if not name:
            continue
        parts = name.split()
        if len(parts) == 1:
            creators.append({"creatorType": "author", "firstName": "",
                             "lastName": parts[0]})
        else:
            creators.append({"creatorType": "author",
                             "firstName": " ".join(parts[:-1]),
                             "lastName": parts[-1]})
    return creators


def _year_from_date(date_value: str | None) -> int | None:
    if not date_value:
        return None
    import re
    m = re.search(r"(19|20)\d{2}", str(date_value))
    return int(m.group(0)) if m else None


def normalise_item(data: dict, collection: str | None = None) -> dict:
    """Map one raw Zotero item JSON to the iOS-agreed pull shape:
    {title, authors, year, doi, url, key, updated_at, collection}.
    Missing fields become "" / None — never invented. ``authors`` are
    display-name strings; ``updated_at`` is the raw dateModified
    string (or "" when Zotero sent none)."""
    data = data or {}
    item = data.get("data") or data
    title = str(item.get("title") or "").strip()
    authors = [_creator_display_name(c) for c in (item.get("creators") or [])]
    authors = [a for a in authors if a]
    year = _year_from_date(item.get("date"))
    doi = str(item.get("DOI") or item.get("doi") or "").strip()
    url = str(item.get("url") or "").strip()
    key = str(item.get("key") or data.get("key") or "").strip()
    updated_at = str(item.get("dateModified") or "").strip()
    collections = item.get("collections") or []
    coll = collection or (str(collections[0]) if collections else "") or ""
    return {"title": title, "authors": authors, "year": year,
            "doi": doi, "url": url, "key": key,
            "updated_at": updated_at, "collection": coll}


def fetch_items(collection: str | None = None, since: str | None = None,
                limit: int = 25, api_key: str | None = None,
                user_id: str | int | None = None) -> list[dict]:
    """GET /users/{user_id}/items: pull library entries, newest first.

    ``collection`` limits to one collection key; ``since`` (an ISO
    timestamp) keeps only items modified after it. Returns normalised
    items (see ``normalise_item``). Network / auth failures raise the
    same PluginError shapes as ``save_item``.
    """
    key = _api_key(api_key)
    uid = _user_id(user_id)
    params: dict = {"format": "json", "limit": max(1, min(limit, 100)),
                    "sort": "dateModified", "direction": "desc"}
    if since:
        params["since"] = since
    path = f"/users/{uid}/items"
    if collection:
        path = f"/users/{uid}/collections/{collection}/items"
    try:
        resp = httpx.get(f"{BASE_URL}{path}", params=params,
                         headers={"Zotero-API-Key": key,
                                  "Zotero-API-Version": "3"},
                         timeout=30)
    except httpx.HTTPError as e:
        raise PluginError("Zotero 请求失败：网络错误，请检查网络后重试") from e
    _check_status(resp, "读取")
    try:
        raw = resp.json()
    except ValueError as e:
        raise PluginError("Zotero 请求失败：返回内容不是合法 JSON") from e
    items = [normalise_item(entry, collection=collection)
             for entry in (raw or [])]
    if since:
        cutoff = _parse_updated_at(since)
        if cutoff is not None:
            items = [it for it in items
                     if (_parse_updated_at(it.get("updated_at")) or cutoff) > cutoff]
    return items


def _paper_item(paper: dict, item_key: str) -> dict:
    """One local paper -> one Zotero journalArticle item dict (with a
    client-assigned 8-char key, so a following note item in the same
    batch can reference it as parentItem)."""
    title = str((paper or {}).get("title") or "").strip()
    if not title:
        raise PluginError("Zotero 推送失败：有论文标题为空")
    item: dict = {"itemType": "journalArticle", "title": title,
                  "key": item_key,
                  "creators": _authors_to_creators((paper or {}).get("authors"))}
    doi = str(paper.get("doi") or "").strip()
    if doi:
        item["DOI"] = doi
    url = str(paper.get("url") or "").strip()
    if url:
        item["url"] = url
    year = paper.get("year")
    if year:
        item["date"] = str(year)
    abstract = str(paper.get("abstract") or "").strip()
    if abstract:
        item["abstractNote"] = abstract
    return item


def push_items(papers: list[dict], api_key: str | None = None,
               user_id: str | int | None = None) -> dict:
    """POST /users/{user_id}/items with the selected local papers.

    Each paper carries title / authors / year / doi / url / abstract /
    notes. Notes become a Zotero note item parented to the paper item
    in the same batch (via the client-assigned key). Returns the parsed
    Zotero response (``successful`` / ``failed``). An empty list raises
    PluginError instead of posting nothing.
    """
    import secrets
    import string

    if not papers:
        raise PluginError("Zotero 推送失败：未选中任何论文")
    key = _api_key(api_key)
    uid = _user_id(user_id)
    alphabet = string.ascii_uppercase + string.digits
    batch: list[dict] = []
    for paper in papers:
        item_key = "".join(secrets.choice(alphabet) for _ in range(8))
        batch.append(_paper_item(paper, item_key))
        notes = str((paper or {}).get("notes") or "").strip()
        if notes:
            import html as _html
            escaped = "<br>".join(
                _html.escape(line) for line in notes.splitlines())
            batch.append({"itemType": "note", "parentItem": item_key,
                          "note": f"<p>{escaped}</p>"})
    try:
        resp = httpx.post(f"{BASE_URL}/users/{uid}/items",
                          json=batch,
                          headers={"Zotero-API-Key": key,
                                   "Zotero-API-Version": "3",
                                   "Content-Type": "application/json"},
                          timeout=30)
    except httpx.HTTPError as e:
        raise PluginError("Zotero 请求失败：网络错误，请检查网络后重试") from e
    _check_status(resp, "写入")
    try:
        return resp.json()
    except ValueError as e:
        raise PluginError("Zotero 请求失败：返回内容不是合法 JSON") from e


def _match_key(item: dict) -> str | None:
    """Identity for conflict matching: lowercased DOI first, else the
    normalised title. None when neither exists (unmatchable items
    never conflict — they are simply different papers)."""
    doi = str((item or {}).get("doi") or "").strip().lower()
    if doi:
        return f"doi:{doi}"
    title = str((item or {}).get("title") or "").strip().lower()
    if not title:
        return None
    import re
    return "title:" + re.sub(r"\s+", " ", title)


def detect_conflicts(local_items: list[dict],
                     remote_items: list[dict]) -> list[dict]:
    """Last-writer-wins on ``updated_at`` between local and remote
    copies of the same paper (matched by DOI, else normalised title).

    Returns one entry per paper present on both sides with differing
    stamps: {key, title, doi, local_updated_at, remote_updated_at,
    winner ("local" | "remote"), newer_side ("本地" | "Zotero")}.
    A tie goes to the remote (incoming) side — the same tie rule as
    the subscription sync, so a tie is deterministic for a given push
    order. Items with no stamp on either side, or equal stamps, are
    not conflicts; items present on only one side are not conflicts
    either (they are simply new there). Nothing is overwritten here:
    the caller decides what to apply from ``winner``.
    """
    remote_by_key: dict[str, dict] = {}
    for remote in remote_items or []:
        k = _match_key(remote)
        if k is not None:
            remote_by_key.setdefault(k, remote)
    conflicts: list[dict] = []
    for local in local_items or []:
        k = _match_key(local)
        if k is None:
            continue
        remote = remote_by_key.get(k)
        if remote is None:
            continue
        local_at = _parse_updated_at(str(local.get("updated_at") or "") or None)
        remote_at = _parse_updated_at(str(remote.get("updated_at") or "") or None)
        if local_at is None or remote_at is None:
            continue
        if local_at == remote_at:
            continue
        if remote_at > local_at:
            winner, newer_side = "remote", "Zotero"
        else:
            winner, newer_side = "local", "本地"
        conflicts.append({
            "key": k,
            "title": str(local.get("title") or remote.get("title") or ""),
            "doi": str(local.get("doi") or remote.get("doi") or ""),
            "local_updated_at": str(local.get("updated_at") or ""),
            "remote_updated_at": str(remote.get("updated_at") or ""),
            "winner": winner,
            "newer_side": newer_side,
        })
    return conflicts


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
        raise PluginError("Zotero 请求失败：网络错误，请检查网络后重试") from e
    if resp.status_code == 401:
        raise PluginError("Zotero 请求失败：API Key 无效（401），请检查后重新粘贴",
                          status=401)
    if resp.status_code == 403:
        raise PluginError("Zotero 请求失败：该 Key 没有写入此文库的权限（403）",
                          status=403)
    if resp.status_code == 429:
        raise PluginError("Zotero 请求失败：请求过于频繁（429），请稍后重试",
                          status=429)
    if resp.status_code >= 400:
        raise PluginError(f"Zotero 请求失败：HTTP {resp.status_code}",
                          status=resp.status_code)
    try:
        return resp.json()
    except ValueError as e:
        raise PluginError("Zotero 请求失败：返回内容不是合法 JSON") from e
