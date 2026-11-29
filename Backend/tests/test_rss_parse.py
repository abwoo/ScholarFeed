from adapters.rss.parser import feed_status, parse_feed_bytes

RSS2 = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Nature</title>
<item><title>EEG decoding with deep nets</title><link>https://example.org/1</link>
<description>Abstract here.</description><pubDate>Mon, 24 Nov 2026 10:00:00 GMT</pubDate></item>
<item><title>Second paper</title><link>https://example.org/2</link></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<title>arXiv cs.AI</title>
<entry><title>Agentic AI for science</title><link href="https://arxiv.org/abs/2601.00001"/>
<summary>Summary.</summary><published>2026-11-25T00:00:00Z</published>
<author><name>Jane Doe</name></author></entry></feed>"""

JSONFEED = b"""{"version": "https://jsonfeed.org/version/1", "title": "Test",
"items": [{"id": "1", "title": "JSON paper", "url": "https://example.org/j",
"date_published": "2026-11-25T00:00:00Z"}]}"""

RDF = b"""<?xml version="1.0"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
xmlns="http://purl.org/rss/1.0/"><channel><title>Old feed</title></channel>
<item><title>RDF paper</title><link>https://example.org/r</link></item></rdf:RDF>"""


def test_rss2_parses_two_items():
    kind, items = parse_feed_bytes(RSS2)
    assert kind == "rss" and len(items) == 2
    assert items[0].title == "EEG decoding with deep nets"
    assert items[0].abstract == "Abstract here."
    assert items[0].published is not None


def test_atom_parses_author_and_date():
    kind, items = parse_feed_bytes(ATOM)
    assert kind == "atom" and len(items) == 1
    assert items[0].authors == ["Jane Doe"]
    assert items[0].published is not None


def test_json_feed_parses():
    kind, items = parse_feed_bytes(JSONFEED)
    assert kind == "json_feed" and items[0].title == "JSON paper"


def test_rdf_parses():
    kind, items = parse_feed_bytes(RDF)
    assert kind == "rss" and items[0].title == "RDF paper"


def test_not_feed_and_empty_status():
    assert parse_feed_bytes(b"<html><body>hi</body></html>") == ("not_feed", [])
    assert feed_status([]) == "EMPTY"
