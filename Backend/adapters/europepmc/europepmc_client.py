"""Europe PMC REST API (www.ebi.ac.uk/europepmc/webservices/rest). No key required.
Also the fallback full-text source (PMC) when a paywall blocks the publisher PDF.
NOTE: some cloud IPs have been seen 403-blocked on Europe PMC search RSS;
the REST search API is the supported path here; health_check reports the real status.
Search RSS (https://europepmc.org/searchrss?query=<query>&mode=rss) was retested
2026-11-30 from this cloud IP: HTTP 403, Cloudflare "Just a moment..." challenge
page — the endpoint exists but is not reachable from here. Do not treat that
403 as the source being dead; use the REST API instead."""
from __future__ import annotations

import datetime as dt
import json
import urllib.parse
import urllib.request

from adapters.base import HealthResult, RawItem
from adapters.registry import register

BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
SEARCH_RSS_BASE = "https://europepmc.org/searchrss"


def search_rss_url(query: str) -> str:
    """Build a Europe PMC search-RSS URL for a query.

    Pure URL construction (no network): the endpoint is Cloudflare-blocked
    from some cloud IPs (see module docstring), so callers must check it
    with check_feed and treat HTTP 403 as "blocked from here", not "dead".
    """
    qs = urllib.parse.urlencode({"query": query, "mode": "rss"})
    return f"{SEARCH_RSS_BASE}?{qs}"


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
