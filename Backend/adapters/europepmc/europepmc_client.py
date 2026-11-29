"""Europe PMC REST API (www.ebi.ac.uk/europepmc/webservices/rest). No key required.
Also the fallback full-text source (PMC) when a paywall blocks the publisher PDF.
NOTE: cloud IPs have been seen 403-blocked on Europe PMC search RSS (FeedFlow_Pending);
the REST search API is the supported path here; health_check reports the real status."""
from __future__ import annotations

import datetime as dt
import json
import urllib.parse
import urllib.request

from adapters.base import HealthResult, RawItem
from adapters.registry import register

BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "ScholarFeed/0.1"})
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read())


@register("europe_pmc")
class EuropePMCAdapter:
    source_type = "europe_pmc"

    def __init__(self, source_id: str, **kwargs):
        self.source_id = source_id  # Europe PMC query, e.g. 'TITLE:"EEG decoding"'

    def fetch(self, since: dt.datetime | None = None, limit: int = 25) -> list[RawItem]:
        query = self.source_id
        if since:
            query += f' AND FIRST_PDATE:[{since.strftime("%Y-%m-%d")} TO 3000-01-01]'
        qs = urllib.parse.urlencode({"query": query, "format": "json", "pageSize": limit,
                                     "resultType": "core"})
        data = _get_json(f"{BASE}?{qs}")
        items = []
        for r in data.get("resultList", {}).get("result", []):
            items.append(RawItem(
                title=r.get("title", ""), abstract=r.get("abstractText"),
                authors=[a.get("fullName", "") for a in r.get("authorList", {}).get("author", [])],
                journal=r.get("journalInfo", {}).get("journal", {}).get("title"),
                doi=r.get("doi"), pmid=r.get("pmid"),
                url=f"https://europepmc.org/article/MED/{r['pmid']}" if r.get("pmid") else None,
                published=_parse(r.get("firstPublicDate")),
                identifiers={"pmcid": r.get("pmcid", ""), "is_open_access": str(r.get("isOpenAccess"))}))
        return items

    def health_check(self) -> HealthResult:
        try:
            _get_json(f"{BASE}?query=EEG&format=json&pageSize=1")
            return HealthResult(source_id=self.source_id, ok=True, http_status=200, status="ok")
        except Exception as e:  # noqa: BLE001
            return HealthResult(source_id=self.source_id, ok=False, status="error", detail=str(e))


def _parse(s):
    if not s:
        return None
    try:
        return dt.datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None
