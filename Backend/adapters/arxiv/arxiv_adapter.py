"""arXiv API (Atom) + arXiv RSS. API: http://export.arxiv.org/api/query (no key).
Rate limit: arXiv asks for ≤1 req / 3 s; the scheduler enforces the gap."""
from __future__ import annotations

import datetime as dt
import http.client
import time
import urllib.error
import urllib.parse
import urllib.request

from adapters.base import MAX_RETRY_AFTER_S, HealthResult, RateLimitedError, RawItem
from adapters.base import backoff_delay
from adapters.registry import register
from adapters.rss.parser import parse_feed_bytes

API = "http://export.arxiv.org/api/query"
MAX_RETRIES = 3


def _get_with_retry(url: str, headers: dict, max_retries: int = MAX_RETRIES,
                    sleep=None) -> bytes:
    """GET with retry on transient failures.

    arXiv's export API intermittently drops connections (RemoteDisconnected)
    even on queries that succeed minutes later, so a single failure must not
    mark the source dead. Retries cover dropped connections, timeouts and
    429/503; other HTTP errors raise immediately.
    """
    sleep = sleep or time.sleep
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                return res.read()
        except urllib.error.HTTPError as e:
            last_exc = e
            if e.code in (429, 503) and attempt < max_retries:
                retry_after = e.headers.get("Retry-After")
                try:
                    reset_in = float(retry_after) if retry_after else None
                except ValueError:
                    reset_in = None
                if reset_in is not None and reset_in > MAX_RETRY_AFTER_S:
                    # Budget exhausted until a distant reset (e.g. 62177 s):
                    # sleeping that long would stall the run for ~17 h.
                    raise RateLimitedError("arxiv", status=e.code,
                                           retry_after=retry_after) from e
                sleep(backoff_delay(attempt, retry_after))
                continue
            raise
        except (http.client.RemoteDisconnected, urllib.error.URLError,
                TimeoutError, ConnectionError, OSError) as e:
            last_exc = e
            if attempt < max_retries:
                sleep(backoff_delay(attempt))
                continue
            raise
    raise last_exc  # type: ignore[misc]


@register("arxiv")
class ArxivAdapter:
    source_type = "arxiv"

    def __init__(self, source_id: str, **kwargs):
        self.source_id = source_id  # arXiv query, e.g. cat:cs.AI OR all:"EEG decoding"

    def fetch(self, since: dt.datetime | None = None, limit: int = 50) -> list[RawItem]:
        # arXiv's id_list is a separate API parameter, not a search_query term:
        # passing "id_list:2611.xxxxx" as search_query silently returns 0 items.
        # (Found 2026-11-30 econ/math validation, when fetching full abstracts
        # for the top-3 deep dives by arXiv ID.)
        if self.source_id.startswith("id_list:"):
            qs = urllib.parse.urlencode({"id_list": self.source_id[len("id_list:"):],
                                         "max_results": limit})
        else:
            qs = urllib.parse.urlencode({"search_query": self.source_id, "start": 0,
                                         "max_results": limit, "sortBy": "submittedDate",
                                         "sortOrder": "descending"})
        kind, items = parse_feed_bytes(
            _get_with_retry(f"{API}?{qs}", {"User-Agent": "ScholarFeed/0.1"}))
        out = []
        for it in items:
            arxiv_id = None
            if it.url:
                arxiv_id = it.url.rstrip("/").split("/")[-1].replace("v1", "").replace("v2", "")
            it.arxiv_id = arxiv_id
            it.extra["source"] = "arxiv"
            # The Atom feed title here is the API query string
            # ("ArXiv Query: search_query=..."), not a journal — never use it
            # as the journal. Preprints are labelled with the server name.
            it.journal = "arXiv"
            it.extra["journal_source"] = "preprint_server"
            out.append(it)
        return out

    def fetch_rss(self, category: str = "cs.AI", limit: int = 50) -> list[RawItem]:
        """arXiv RSS per category, e.g. https://rss.arxiv.org/rss/cs.AI (same 3 s gap rule).

        NOTE: rss.arxiv.org has returned 0 items for every category probed
        in four consecutive checks (EEG/BCI, AI for Science, econ/math,
        and the 2026-11-30 full source census) while the API stays healthy.
        Prefer the arXiv API for discovery; use this only as a fallback.
        """
        _, items = parse_feed_bytes(_get_with_retry(
            f"https://rss.arxiv.org/rss/{category}", {"User-Agent": "ScholarFeed/0.1"}))
        for it in items[:limit]:
            it.journal = "arXiv"
            it.extra["journal_source"] = "preprint_server"
        return items[:limit]

    def health_check(self) -> HealthResult:
        try:
            # Small probe, same retry policy as fetch: one dropped connection
            # must not report the source dead.
            _get_with_retry(f"{API}?search_query=all:electron&max_results=1",
                            {"User-Agent": "ScholarFeed/0.1"})
            return HealthResult(source_id=self.source_id, ok=True, http_status=200, status="ok")
        except Exception as e:  # noqa: BLE001
            return HealthResult(source_id=self.source_id, ok=False, status="error", detail=str(e))
