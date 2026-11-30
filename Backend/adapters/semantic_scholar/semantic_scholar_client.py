"""Semantic Scholar Graph API (api.semanticscholar.org/graph/v1). No key for basic use
(100 req / 5 min unauthenticated); API key via env SEMANTIC_SCHOLAR_API_KEY if supplied.

Rate-limit behaviour (verified 2026-11-30 on this shared IP): anonymous calls
429 immediately — the shared egress IP has exhausted the unauthenticated
budget. `_get_json` retries 429 with exponential backoff (2/4/8 s,
Retry-After wins) and then raises `RateLimitedError`, a clear, catchable
signal. Remediation is an API key (optional enhancement, not a product
prerequisite) or a different egress IP.
"""
from __future__ import annotations

import datetime as dt
import os
import urllib.error
import urllib.parse

from adapters.base import (USER_AGENT, HealthResult, RawItem, RateLimitedError,
                           fetch_json_with_backoff)
from adapters.registry import register

BASE = "https://api.semanticscholar.org/graph/v1/paper/search"
FIELDS = "title,abstract,authors,year,venue,externalIds,url,openAccessPdf"


def _get_json(url: str) -> dict:
    headers = {"User-Agent": USER_AGENT}
    if os.environ.get("SEMANTIC_SCHOLAR_API_KEY"):
        headers["x-api-key"] = os.environ["SEMANTIC_SCHOLAR_API_KEY"]
    return fetch_json_with_backoff(url, headers, source="semantic_scholar")


@register("semantic_scholar")
class SemanticScholarAdapter:
    source_type = "semantic_scholar"

    def __init__(self, source_id: str, **kwargs):
        self.source_id = source_id  # free-text query

    def fetch(self, since: dt.datetime | None = None, limit: int = 25) -> list[RawItem]:
        qs = urllib.parse.urlencode({"query": self.source_id, "limit": limit, "fields": FIELDS})
        data = _get_json(f"{BASE}?{qs}")
        items = []
        for p in data.get("data", []):
            ext = p.get("externalIds", {})
            year = p.get("year")
            items.append(RawItem(
                title=p.get("title", ""), abstract=p.get("abstract"),
                authors=[a.get("name", "") for a in p.get("authors", [])],
                journal=p.get("venue"), doi=ext.get("DOI"), pmid=ext.get("PubMed"),
                arxiv_id=ext.get("ArXiv"), url=p.get("url"),
                published=dt.datetime(year, 1, 1, tzinfo=dt.timezone.utc) if year else None,
                extra={"open_access_pdf": (p.get("openAccessPdf") or {}).get("url")}))
        return items

    def health_check(self) -> HealthResult:
        try:
            _get_json(f"{BASE}?query=EEG&limit=1&fields=title")
            return HealthResult(source_id=self.source_id, ok=True, http_status=200, status="ok")
        except RateLimitedError as e:
            return HealthResult(source_id=self.source_id, ok=False, http_status=429,
                                status="rate_limited", detail=str(e))
        except urllib.error.HTTPError as e:
            return HealthResult(source_id=self.source_id, ok=False, http_status=e.code,
                                status="rate_limited" if e.code == 429 else "error", detail=str(e))
        except Exception as e:  # noqa: BLE001
            return HealthResult(source_id=self.source_id, ok=False, status="error", detail=str(e))
