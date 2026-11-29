"""OpenAlex API (api.openalex.org). No key for basic use.

WARNING: shared-IP daily quota is unstable (monitor-plan.md) — DO NOT use as primary
source. Use only for metadata enrichment (see enrichment/enrich.py) with graceful
degradation when the quota is exhausted.
"""
from __future__ import annotations

import datetime as dt
import json
import urllib.parse
import urllib.request

from adapters.base import HealthResult, RawItem
from adapters.registry import register

BASE = "https://api.openalex.org/works"


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "ScholarFeed/0.1"})
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read())


@register("openalex")
class OpenAlexAdapter:
    source_type = "openalex"

    def __init__(self, source_id: str, email: str = "", **kwargs):
        self.source_id = source_id  # OpenAlex filter, e.g. "search:EEG decoding"
        self.email = email

    def fetch(self, since: dt.datetime | None = None, limit: int = 25) -> list[RawItem]:
        qs = urllib.parse.urlencode({"search": self.source_id, "per-page": limit,
                                     **({"mailto": self.email} if self.email else {})})
        data = _get_json(f"{BASE}?{qs}")
        items = []
        for w in data.get("results", []):
            authors = [a.get("author", {}).get("display_name", "") for a in w.get("authorships", [])]
            items.append(RawItem(
                title=w.get("title", ""), abstract=_reconstruct(w.get("abstract_inverted_index")),
                authors=[a for a in authors if a],
                journal=(w.get("primary_location") or {}).get("source", {}).get("display_name"),
                doi=(w.get("doi") or "").replace("https://doi.org/", "") or None,
                url=w.get("doi") or w.get("id"),
                published=_parse(w.get("publication_date")),
                identifiers={"openalex_id": w.get("id", "")}))
        return items

    def enrich_by_doi(self, doi: str) -> dict:
        """Metadata enrichment for one DOI; returns {} on quota error (never raises)."""
        try:
            return _get_json(f"{BASE}/https://doi.org/{urllib.parse.quote(doi)}")
        except Exception:  # noqa: BLE001 - quota exhaustion is expected
            return {}

    def health_check(self) -> HealthResult:
        try:
            _get_json(f"{BASE}?per-page=1")
            return HealthResult(source_id=self.source_id, ok=True, http_status=200, status="ok")
        except Exception as e:  # noqa: BLE001
            return HealthResult(source_id=self.source_id, ok=False, status="error", detail=str(e))


def _reconstruct(inv) -> str | None:
    if not inv:
        return None
    words = sorted(((pos, w) for w, poss in inv.items() for pos in poss))
    return " ".join(w for _, w in words)


def _parse(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s).replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None
