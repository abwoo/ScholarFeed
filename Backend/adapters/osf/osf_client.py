"""OSF API (api.osf.io/v2). No key for public preprints; authenticated access via
OSF_TOKEN env for private nodes. Covers OSF Preprints (incl. PsyArXiv)."""
from __future__ import annotations

import datetime as dt
import json
import os
import urllib.parse
import urllib.request

from adapters.base import HealthResult, RawItem
from adapters.registry import register

BASE = "https://api.osf.io/v2/preprints/"


def _get_json(url: str) -> dict:
    headers = {"User-Agent": "ScholarFeed/0.1"}
    if os.environ.get("OSF_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['OSF_TOKEN']}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read())


@register("osf")
class OSFAdapter:
    source_type = "osf"

    def __init__(self, source_id: str, **kwargs):
        self.source_id = source_id  # search text

    def fetch(self, since: dt.datetime | None = None, limit: int = 25) -> list[RawItem]:
        qs = urllib.parse.urlencode({"filter[title,description,tags]": self.source_id,
                                     "page[size]": limit})
        data = _get_json(f"{BASE}?{qs}")
        items = []
        for p in data.get("data", []):
            a = p.get("attributes", {})
            items.append(RawItem(
                title=a.get("title", ""), abstract=a.get("description"),
                doi=(a.get("doi") or "").replace("https://doi.org/", "") or None,
                url=a.get("preprint_doi") or p.get("links", {}).get("html"),
                published=_parse(a.get("date_published")),
                extra={"provider": (a.get("provider") or {}).get("name")}))
        return items

    def health_check(self) -> HealthResult:
        try:
            _get_json(f"{BASE}?page[size]=1")
            return HealthResult(source_id=self.source_id, ok=True, http_status=200, status="ok")
        except Exception as e:  # noqa: BLE001
            return HealthResult(source_id=self.source_id, ok=False, status="error", detail=str(e))


def _parse(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
