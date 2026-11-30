"""Feed health check — HTTP status, redirect, XML shape,
parse success rate. Network fetch is stdlib urllib (no extra deps).

Two kinds of sources, two checkers — do not mix them:
- RSS/Atom/JSON Feed URLs -> check_feed() below.
- API endpoints (PubMed E-utilities, arXiv API, bioRxiv/Europe PMC JSON,
  Crossref, OpenAlex, ...) -> each adapter's health_check(), via
  check_source_health(). check_feed() on a JSON API endpoint used to report
  "not_xml"/"stale"/"empty" and look like a dead source; it now returns
  status "not_applicable" for non-feed responses instead.
"""
from __future__ import annotations

import logging
import time
import urllib.error
import urllib.request

from adapters.base import HealthResult
from adapters.rss.parser import feed_status, parse_feed_bytes

logger = logging.getLogger(__name__)

HEADERS = {"User-Agent": "ScholarFeed/0.1 (feed health check)",
           "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*;q=0.1"}

MAX_RETRIES = 2


def _is_json_response(data: bytes, content_type: str) -> bool:
    return "application/json" in content_type.lower() or data.lstrip().startswith(b"{")


def check_feed(url: str, timeout: int = 20, retries: int = MAX_RETRIES) -> HealthResult:
    """Health of one RSS/Atom/JSON-Feed URL.

    Transient network errors (dropped connection, timeout, DNS) are retried
    with exponential backoff (1s, 2s); HTTP errors such as 404/403 are not
    retried — a 403 from a bot challenge is reported as rate_limited, not
    retried into a ban. A JSON body (i.e. an API endpoint, not a feed)
    returns status "not_applicable": use the adapter's health_check instead.
    """
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as res:
                data = res.read(12 * 1024 * 1024 + 1)
                http_status = res.status
                content_type = res.headers.get("Content-Type", "")
            break
        except urllib.error.HTTPError as e:
            # Fixed Chinese detail; the raw exception (which can echo
            # the URL) goes to the server log only.
            logger.warning("订阅源健康检查失败：HTTP %s", e.code)
            if e.code == 404:
                detail = "上游返回 404，未找到该订阅源"
            elif e.code in (401, 403, 429):
                detail = "上游限流或拒绝访问，请稍后重试"
            else:
                detail = f"上游返回错误（HTTP {e.code}）"
            status = ("rate_limited" if e.code in (401, 403, 429)
                      else "error")
            return HealthResult(source_id=url, ok=False, http_status=e.code, status=status, detail=detail)
        except (OSError, ValueError) as e:
            last_exc = e
            if attempt < retries:
                time.sleep(1.0 * (2 ** attempt))
                continue
            logger.warning("订阅源健康检查网络失败：%s", type(e).__name__)
            return HealthResult(source_id=url, ok=False, status="error",
                                detail="网络错误：无法连接上游，请稍后重试")
    else:  # pragma: no cover - loop only exits via break/return
        return HealthResult(source_id=url, ok=False, status="error",
                            detail=str(last_exc) if last_exc else "unknown error")
    if len(data) > 12 * 1024 * 1024:
        return HealthResult(source_id=url, ok=False, http_status=http_status,
                            status="error", detail="订阅源响应超过 12MB，已跳过")
    if _is_json_response(data, content_type):
        return HealthResult(source_id=url, ok=False, http_status=http_status,
                            status="not_applicable",
                            detail="该地址返回 JSON，不是 RSS/Atom 订阅源，"
                                   "请用来源适配器的健康检查，不要用 check_feed。")
    kind, items = parse_feed_bytes(data)
    if kind == "not_feed":
        return HealthResult(source_id=url, ok=False, http_status=http_status,
                            status="not_xml", detail=f"XML root kind: {kind}")
    if kind == "api_error":
        return HealthResult(source_id=url, ok=False, http_status=http_status,
                            status="error", detail="Atom error response")
    st = feed_status(items)
    latest = max((i.published for i in items if i.published), default=None)
    return HealthResult(source_id=url, ok=st in ("OK", "OK_UNDATED"), http_status=http_status,
                        status={"OK": "ok", "OK_UNDATED": "ok", "EMPTY": "empty",
                                "STALE_REVIEW": "stale"}.get(st, "error"),
                        items=len(items), latest_date=latest, detail=f"kind={kind} status={st}")


def check_source_health(source_type: str, source_id: str) -> HealthResult:
    """Route a health check to the right checker for the source kind.

    RSS/Atom/JSON-Feed sources go through check_feed(); everything else
    (PubMed, arXiv API, bioRxiv, Europe PMC, Crossref, ...) goes through
    that adapter's health_check(), which probes the real API instead of
    trying to parse JSON as XML.
    """
    if source_type in ("rss", "atom", "json_feed"):
        return check_feed(source_id)
    try:
        from adapters.registry import get_adapter
        adapter = get_adapter(source_type, source_id)
    except ValueError as e:
        return HealthResult(source_id=source_id, ok=False, status="not_applicable",
                            detail=str(e))
    return adapter.health_check()
