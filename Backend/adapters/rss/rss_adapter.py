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

    def fetch(self, since: dt.datetime | None = None, limit: int = 50,
              keywords: list[str] | None = None,
              trusted_source: bool = False) -> list[RawItem]:
        """keywords (optional, generic): pre-ingest topic filter, applied
        here before items are returned. trusted_source=True skips the
        strict filter — only for a feed already topic-scoped (e.g. the
        NBER working-paper feed, which is pulled as a whole); see
        ingestion.topic_filter. Default False keeps existing behaviour.
        """
        req = urllib.request.Request(self.source_id, headers={
            "User-Agent": "ScholarFeed/0.1 (academic feed reader)",
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*;q=0.1"})
        with urllib.request.urlopen(req, timeout=20) as res:
            kind, items = parse_feed_bytes(res.read(12 * 1024 * 1024 + 1))
        if since:
            items = [i for i in items if not i.published or i.published >= since]
        if keywords:
            from ingestion.topic_filter import filter_items_by_keywords
            items = filter_items_by_keywords(items, keywords,
                                             trusted_source=trusted_source)
        return items[:limit]

    def health_check(self) -> HealthResult:
        return check_feed(self.source_id)
