"""bioRxiv / medRxiv API (api.biorxiv.org / api.medrxiv.org). No key required.
Endpoints: /details/{server}/{interval}/{cursor}/{format} and /pubs/{server}/{interval}/{cursor}."""
from __future__ import annotations

import datetime as dt
import json
import urllib.request

from adapters.base import HealthResult, RawItem
from adapters.registry import register


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "ScholarFeed/0.1"})
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read())


@register("biorxiv")
@register("medrxiv")
class BioRxivAdapter:
    source_type = "biorxiv"

    def __init__(self, source_id: str = "biorxiv", **kwargs):
        self.source_id = source_id  # "biorxiv" or "medrxiv"

    def fetch(self, since: dt.datetime | None = None, limit: int = 50) -> list[RawItem]:
        since = since or (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1))
        start = since.strftime("%Y-%m-%d")
        end = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
        url = f"https://api.{self.source_id}.org/details/{self.source_id}/{start}/{end}/0/json"
        data = _get_json(url)
        items = []
        for rec in data.get("collection", [])[:limit]:
            items.append(RawItem(
                title=rec.get("title", ""), abstract=rec.get("abstract"),
                authors=[a.strip() for a in (rec.get("authors") or "").split(";") if a.strip()],
                journal="bioRxiv" if self.source_id == "biorxiv" else "medRxiv",
                doi=rec.get("doi"),
                url=f"https://doi.org/{rec['doi']}" if rec.get("doi") else None,
                published=_parse(rec.get("date")),
                extra={"category": rec.get("category"), "version": rec.get("version")}))
        return items

    def health_check(self) -> HealthResult:
        try:
            _get_json(f"https://api.{self.source_id}.org/details/{self.source_id}/2026-01-01/2026-01-02/0/json")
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
