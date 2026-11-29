"""Feed health check — reuses check_feedflow.py logic: HTTP status, redirect, XML shape,
parse success rate. Network fetch is stdlib urllib (no extra deps)."""
from __future__ import annotations

import urllib.error
import urllib.request

from adapters.base import HealthResult
from adapters.rss.parser import feed_status, parse_feed_bytes

HEADERS = {"User-Agent": "ScholarFeed/0.1 (feed health check)",
           "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*;q=0.1"}


def check_feed(url: str, timeout: int = 20) -> HealthResult:
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            data = res.read(12 * 1024 * 1024 + 1)
            http_status = res.status
    except urllib.error.HTTPError as e:
        status = ("rate_limited" if e.code in (401, 403, 429)
                  else "error")
        return HealthResult(source_id=url, ok=False, http_status=e.code, status=status, detail=str(e))
    except (OSError, ValueError) as e:
        return HealthResult(source_id=url, ok=False, status="error", detail=str(e))
    if len(data) > 12 * 1024 * 1024:
        return HealthResult(source_id=url, ok=False, http_status=http_status,
                            status="error", detail="response exceeds 12 MiB")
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
