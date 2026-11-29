"""Semantic Scholar Graph API (api.semanticscholar.org/graph/v1). No key for basic use
(100 req / 5 min unauthenticated); API key via env SEMANTIC_SCHOLAR_API_KEY if supplied."""
from __future__ import annotations

import datetime as dt
import json
import os
import urllib.parse
import urllib.request

from adapters.base import HealthResult, RawItem
from adapters.registry import register

BASE = "https://api.semanticscholar.org/graph/v1/paper/search"
FIELDS = "title,abstract,authors,year,venue,externalIds,url,openAccessPdf"


def _get_json(url: str) -> dict:
    headers = {"User-Agent": "ScholarFeed/0.1"}
    if os.environ.get("SEMANTIC_SCHOLAR_API_KEY"):
        headers["x-api-key"] = os.environ["SEMANTIC_SCHOLAR_API_KEY"]
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read())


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
        except Exception as e:  # noqa: BLE001
            return HealthResult(source_id=self.source_id, ok=False, status="error", detail=str(e))
