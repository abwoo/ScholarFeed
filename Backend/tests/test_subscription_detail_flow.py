"""Subscription detail flow (regression, 2026-11-30 真机反馈第二轮).

Mirrors the iOS fix at the backend level, with no network and no personal
data (all fixtures are generic example.com feeds):

- OPML import must yield subscriptions that carry a feedURL (the detail
  page's data source), and re-importing the same file must be a no-op.
- A mocked RSS fetch must yield articles for the detail page.
- A Today pull over failing/empty feeds must surface a per-source reason
  instead of a silent empty list. The reason format asserted here is the
  one AppState.refreshLocally builds in Swift ("已订阅 N 个源，本次未拉到
  论文：A 源……。"); only real failures are listed per source — a healthy
  feed that simply returned zero items is not a failure, exactly as in
  the Swift code.
"""
from __future__ import annotations

import urllib.error
import urllib.request

from adapters.rss.opml import parse_opml
from adapters.rss.parser import feed_status, parse_feed_bytes
from adapters.rss.rss_adapter import RSSAdapter

OPML = """<?xml version="1.0"?><opml version="2.0"><head><title>t</title></head><body>
<outline text="Core" title="Core"><outline type="rss" text="Feed A" xmlUrl="https://a.example/feed.xml" htmlUrl="https://a.example/"/></outline>
<outline text="Preprints" title="Preprints"><outline type="rss" text="Feed B" xmlUrl="https://b.example/rss" htmlUrl=""/></outline>
</body></opml>"""

RSS_TWO_ITEMS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Feed A</title>
<item><title>EEG decoding with deep nets</title><link>https://example.org/1</link>
<description>Abstract here.</description><pubDate>Mon, 24 Nov 2026 10:00:00 GMT</pubDate></item>
<item><title>Second paper</title><link>https://example.org/2</link></item>
</channel></rss>"""

RSS_EMPTY = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Feed B</title></channel></rss>"""


class _FakeResponse:
    """Minimal urlopen stand-in: RSSAdapter only uses read() + context manager."""

    def __init__(self, data: bytes):
        self._data = data

    def read(self, n=-1):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_opml_import_yields_subscriptions_with_feed_url():
    r = parse_opml(OPML)
    assert r["categories"] == 2
    assert r["unique_urls"] == 2
    # Every entry is a fetchable subscription: the detail page needs a feedURL.
    assert all(e["url"].startswith("https://") for e in r["entries"])


def test_opml_reimport_is_idempotent():
    first = parse_opml(OPML)
    second = parse_opml(OPML)
    assert {e["url"] for e in first["entries"]} == {e["url"] for e in second["entries"]}
    assert first["unique_urls"] == second["unique_urls"] == 2


def test_mocked_rss_fetch_yields_detail_page_articles(monkeypatch):
    def fake(req, timeout=20):
        return _FakeResponse(RSS_TWO_ITEMS)

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    items = RSSAdapter("https://a.example/feed.xml").fetch()
    assert len(items) == 2
    assert items[0].title == "EEG decoding with deep nets"
    assert all(i.title for i in items)


def test_today_pull_with_failing_feeds_reports_reasons_not_silent_empty(monkeypatch):
    def fake(req, timeout=20):
        url = req.full_url
        if "a.example" in url:
            raise urllib.error.HTTPError(url, 404, "Not Found", hdrs=None, fp=None)
        return _FakeResponse(RSS_EMPTY)

    monkeypatch.setattr(urllib.request, "urlopen", fake)

    # Same per-source accounting as AppState.refreshLocally: a failure is
    # recorded only for a real error (here the 404); an empty but healthy
    # feed contributes zero papers and no per-source failure.
    outcomes = []
    for title, url in [("Feed A", "https://a.example/feed.xml"),
                       ("Feed B", "https://b.example/rss")]:
        try:
            items = RSSAdapter(url).fetch()
        except urllib.error.HTTPError as e:
            outcomes.append((title, [], f"{title}：该源返回 HTTP {e.code}"))
            continue
        outcomes.append((title, items, None))

    papers = [i for _, items, _ in outcomes for i in items]
    assert papers == []
    failures = [r for _, _, r in outcomes if r]
    assert failures == ["Feed A：该源返回 HTTP 404"]
    reason = f"已订阅 {len(outcomes)} 个源，本次未拉到论文：" + "；".join(failures) + "。"
    assert "HTTP 404" in reason and "Feed A" in reason

    # The empty feed is distinguishable from a failure, not a silent blank.
    kind, empty_items = parse_feed_bytes(RSS_EMPTY)
    assert kind == "rss" and empty_items == []
    assert feed_status(empty_items) == "EMPTY"
