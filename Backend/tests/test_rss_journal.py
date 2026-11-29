"""RSS journal filling (regression: RSS items used to leave `journal` empty,
so digests showed the source name instead). Feed title fills the journal,
but its provenance is recorded: extra["journal_source"] is "feed_title"
(feed-level) or "item_source" (the item's own <source> element)."""
from adapters.rss.parser import parse_feed_bytes


def test_rss_channel_title_fills_journal():
    data = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<title>Journal of Neural Engineering</title>
<item><title>Paper one</title><link>https://example.org/1</link></item>
</channel></rss>"""
    kind, items = parse_feed_bytes(data)
    assert kind == "rss" and len(items) == 1
    assert items[0].journal == "Journal of Neural Engineering"
    assert items[0].extra["journal_source"] == "feed_title"
    assert items[0].extra["feed_title"] == "Journal of Neural Engineering"


def test_item_source_beats_feed_title():
    # An aggregator feed whose channel title is NOT the article's journal:
    # the item's own <source> wins and is marked as article-level.
    data = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<title>Latest papers feed</title>
<item><title>Paper one</title><link>https://example.org/1</link>
<source url="https://example.org/j">Nature Neuroscience</source></item>
</channel></rss>"""
    _, items = parse_feed_bytes(data)
    assert items[0].journal == "Nature Neuroscience"
    assert items[0].extra["journal_source"] == "item_source"
    assert items[0].extra["feed_title"] == "Latest papers feed"


def test_atom_feed_title_fills_journal_and_is_marked_feed_level():
    data = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<title>arXiv cs.AI</title>
<entry><title>Agentic AI</title><link href="https://arxiv.org/abs/2601.00001"/>
<summary>S.</summary></entry></feed>"""
    kind, items = parse_feed_bytes(data)
    assert kind == "atom"
    # Feed-derived, not article-level: downstream must not treat "arXiv cs.AI"
    # as the paper's journal.
    assert items[0].journal == "arXiv cs.AI"
    assert items[0].extra["journal_source"] == "feed_title"


def test_no_title_leaves_journal_empty():
    data = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Paper one</title><link>https://example.org/1</link></item>
</channel></rss>"""
    _, items = parse_feed_bytes(data)
    assert items[0].journal is None
    assert "journal_source" not in items[0].extra
