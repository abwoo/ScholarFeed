"""RSS/Atom/JSON-Feed adapter (also handles OPML-imported feed URLs)."""
from __future__ import annotations

import datetime as dt
import urllib.request

from adapters.base import HealthResult, RawItem
from adapters.registry import register
from adapters.rss.health import check_feed
from adapters.rss.parser import parse_feed_bytes


@register("rss")
@register("atom")
@register("json_feed")
class RSSAdapter:
    source_type = "rss"

    def __init__(self, source_id: str, **kwargs):
        self.source_id = source_id  # feed URL

    def fetch(self, since: dt.datetime | None = None, limit: int = 50) -> list[RawItem]:
        req = urllib.request.Request(self.source_id, headers={
            "User-Agent": "ScholarFeed/0.1 (academic feed reader)",
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*;q=0.1"})
        with urllib.request.urlopen(req, timeout=20) as res:
            kind, items = parse_feed_bytes(res.read(12 * 1024 * 1024 + 1))
        if since:
            items = [i for i in items if not i.published or i.published >= since]
        return items[:limit]

    def health_check(self) -> HealthResult:
        return check_feed(self.source_id)
