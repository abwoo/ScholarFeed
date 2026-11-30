"""Crossref REST API (api.crossref.org). No key; polite pool via `mailto`.

RATE-LIMIT LESSON: consecutive queries 429 from
the 2nd query on. Rules enforced here: max 6-8 queries per digest run, 2-3 s between
queries, exponential backoff on 429 (Retry-After honoured), then fall back to
PubMed / Europe PMC instead of hard retrying.
"""
from __future__ import annotations

import datetime as dt
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from adapters.base import MAX_RETRY_AFTER_S, HealthResult, RateLimitedError, RawItem
from adapters.base import backoff_delay
from adapters.registry import register

BASE = "https://api.crossref.org/works"
MAX_QUERIES_PER_RUN = 8
MIN_INTERVAL_S = 2.5
MAX_RETRIES_429 = 3


class RateLimiter:
    """Per-run query budget + minimum interval. Shared by the scheduler."""

    def __init__(self, max_queries: int = MAX_QUERIES_PER_RUN, interval: float = MIN_INTERVAL_S):
        self.max_queries = max_queries
        self.interval = interval
        self.used = 0
        self._last: float | None = None

    def acquire(self) -> bool:
        if self.used >= self.max_queries:
            return False
        now = time.monotonic()
        if self._last is not None:
            wait = self.interval - (now - self._last)
            if wait > 0:
                time.sleep(wait)
        self._last = time.monotonic()
        self.used += 1
        return True


def _get_json(url: str, mailto: str = "") -> dict:
    headers = {"User-Agent": f"ScholarFeed/0.1 (mailto:{mailto})" if mailto else "ScholarFeed/0.1"}
    last_exc: Exception | None = None
    for attempt in range(MAX_RETRIES_429 + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                return json.loads(res.read())
        except urllib.error.HTTPError as e:
            last_exc = e
            if e.code == 429 and attempt < MAX_RETRIES_429:
                retry_after = e.headers.get("Retry-After")
                try:
                    reset_in = float(retry_after) if retry_after else None
                except ValueError:
                    reset_in = None
                if reset_in is not None and reset_in > MAX_RETRY_AFTER_S:
                    raise RateLimitedError("crossref", status=429,
                                           retry_after=retry_after) from e
                time.sleep(backoff_delay(attempt, retry_after))
                continue
            raise
    raise last_exc  # type: ignore[misc]


def _clean_abstract(text: str | None) -> str | None:
    """Crossref abstracts often arrive wrapped in JATS tags (<jats:p>...)."""
    if not text:
        return None
    import re as _re
    cleaned = _re.sub(r"<[^>]+>", " ", text)
    cleaned = " ".join(cleaned.split())
    return cleaned or None


def works_to_raw(message: dict) -> list[RawItem]:
    items = []
    now_year = dt.datetime.now(dt.timezone.utc).year
    for w in message.get("items", []):
        title = " ".join(w.get("title", [])).strip()
        authors = []
        for a in w.get("author", []):
            authors.append(f"{a.get('given', '')} {a.get('family', '')}".strip())
        journal = " ".join(w.get("container-title", [])).strip() or None
        pub = None
        for key in ("published-online", "published-print", "created"):
            parts = (w.get(key) or {}).get("date-parts", [[]])[0]
            if len(parts) >= 3:
                pub = dt.datetime(parts[0], parts[1], parts[2], tzinfo=dt.timezone.utc)
                break
        # Date sanity: Crossref's free-text query can return records with
        # implausible dates (real case 2026-11-30: years 2065/2121 on a
        # "from-pub-date:2026-11-29" query). Drop those instead of letting
        # a 2121 "recent" paper top a digest.
        if pub and (pub.year > now_year + 1 or pub.year < 1900):
            continue
        items.append(RawItem(title=title, abstract=_clean_abstract(w.get("abstract")),
                             authors=authors, journal=journal, doi=w.get("DOI"),
                             url=w.get("URL"), published=pub,
                             identifiers={"crossref_type": w.get("type", "")}))
    return items


@register("crossref")
class CrossrefAdapter:
    source_type = "crossref"

    def __init__(self, source_id: str, mailto: str = "", limiter: RateLimiter | None = None, **kwargs):
        self.source_id = source_id  # query string, e.g. "EEG decoding"
        self.mailto = mailto
        self.limiter = limiter or RateLimiter()

    def fetch_by_doi(self, doi: str) -> RawItem | None:
        """DOI completion: fetch one work by DOI (used by enrichment/enrich.py).

        Returns the parsed item, or None when unavailable (404 / rate-limited /
        network error) — enrichment is best-effort and must never raise.
        Verified live 2026-11-30: 10.1038/nature12373 -> 200, 1 item.
        """
        try:
            data = _get_json(f"{BASE}/{urllib.parse.quote(doi)}", mailto=self.mailto)
            items = works_to_raw({"items": [data.get("message", {})]})
            return items[0] if items else None
        except Exception:  # noqa: BLE001 - DOI completion is best-effort
            return None

    def fetch(self, since: dt.datetime | None = None, limit: int = 20) -> list[RawItem]:
        if not self.limiter.acquire():
            # Budget exhausted: caller falls back to PubMed / Europe PMC (see ingestion/scheduler.py)
            return []
        since = since or (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1))
        qs = urllib.parse.urlencode({
            "query": self.source_id,
            "filter": f"from-pub-date:{since.strftime('%Y-%m-%d')}",
            "rows": limit, "sort": "published", "order": "desc",
            **({"mailto": self.mailto} if self.mailto else {})})
        data = _get_json(f"{BASE}?{qs}", mailto=self.mailto)
        return works_to_raw(data.get("message", {}))

    def health_check(self) -> HealthResult:
        try:
            _get_json(f"{BASE}?rows=1", mailto=self.mailto)
            return HealthResult(source_id=self.source_id, ok=True, http_status=200, status="ok")
        except urllib.error.HTTPError as e:
            detail = ("Crossref 限流，请稍后重试" if e.code == 429
                      else f"Crossref 健康检查失败（HTTP {e.code}）")
            return HealthResult(source_id=self.source_id, ok=False, http_status=e.code,
                                status="rate_limited" if e.code == 429 else "error", detail=detail)
        except Exception as e:  # noqa: BLE001
            return HealthResult(source_id=self.source_id, ok=False, status="error",
                                detail="网络错误：无法连接 Crossref")
