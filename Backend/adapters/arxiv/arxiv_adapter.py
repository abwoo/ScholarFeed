"""arXiv API (Atom) + arXiv RSS. API: http://export.arxiv.org/api/query (no key).
Rate limit: arXiv asks for ≤1 req / 3 s; the scheduler enforces the gap."""
from __future__ import annotations

import datetime as dt
import urllib.parse
import urllib.request

from adapters.base import HealthResult, RawItem
from adapters.registry import register
from adapters.rss.parser import parse_feed_bytes

API = "http://export.arxiv.org/api/query"


@register("arxiv")
class ArxivAdapter:
    source_type = "arxiv"

    def __init__(self, source_id: str, **kwargs):
        self.source_id = source_id  # arXiv query, e.g. cat:cs.AI OR all:"EEG decoding"

    def fetch(self, since: dt.datetime | None = None, limit: int = 50) -> list[RawItem]:
        qs = urllib.parse.urlencode({"search_query": self.source_id, "start": 0,
                                     "max_results": limit, "sortBy": "submittedDate",
                                     "sortOrder": "descending"})
        req = urllib.request.Request(f"{API}?{qs}", headers={"User-Agent": "ScholarFeed/0.1"})
        with urllib.request.urlopen(req, timeout=30) as res:
            kind, items = parse_feed_bytes(res.read())
        out = []
        for it in items:
            arxiv_id = None
            if it.url:
                arxiv_id = it.url.rstrip("/").split("/")[-1].replace("v1", "").replace("v2", "")
            it.arxiv_id = arxiv_id
            it.extra["source"] = "arxiv"
            out.append(it)
        return out

    def fetch_rss(self, category: str = "cs.AI", limit: int = 50) -> list[RawItem]:
        """arXiv RSS per category, e.g. https://rss.arxiv.org/rss/cs.AI (same 3 s gap rule)."""
        req = urllib.request.Request(f"https://rss.arxiv.org/rss/{category}",
                                     headers={"User-Agent": "ScholarFeed/0.1"})
        with urllib.request.urlopen(req, timeout=20) as res:
            _, items = parse_feed_bytes(res.read())
        return items[:limit]

    def health_check(self) -> HealthResult:
        try:
            req = urllib.request.Request(f"{API}?search_query=all:electron&max_results=1",
                                         headers={"User-Agent": "ScholarFeed/0.1"})
            with urllib.request.urlopen(req, timeout=20) as res:
                return HealthResult(source_id=self.source_id, ok=res.status == 200,
                                    http_status=res.status, status="ok" if res.status == 200 else "error")
        except Exception as e:  # noqa: BLE001
            return HealthResult(source_id=self.source_id, ok=False, status="error", detail=str(e))
