from adapters.rss.opml import export_opml, parse_opml

SMALL = """<?xml version="1.0"?><opml version="2.0"><head><title>t</title></head><body>
<outline text="EEG" title="EEG"><outline type="rss" text="A" xmlUrl="https://a.example/feed.xml" htmlUrl="https://a.example/"/>
<outline type="rss" text="A dup" xmlUrl="https://a.example/feed.xml" htmlUrl="https://a.example/"/></outline>
<outline text="AI" title="AI"><outline type="rss" text="B" xmlUrl="https://b.example/rss" htmlUrl=""/></outline>
</body></opml>"""

SIX_CATEGORIES = """<?xml version="1.0"?><opml version="2.0"><head><title>t</title></head><body>
<outline text="Core Journals" title="Core Journals"><outline type="rss" text="A" xmlUrl="https://a.example/feed.xml" htmlUrl="https://a.example/"/></outline>
<outline text="Preprints" title="Preprints"><outline type="rss" text="B" xmlUrl="https://b.example/rss" htmlUrl=""/></outline>
<outline text="Databases" title="Databases"><outline type="rss" text="C" xmlUrl="https://c.example/rss" htmlUrl=""/></outline>
<outline text="Conferences" title="Conferences"><outline type="rss" text="D" xmlUrl="https://d.example/rss" htmlUrl=""/></outline>
<outline text="Methods" title="Methods"><outline type="rss" text="E" xmlUrl="https://e.example/rss" htmlUrl=""/></outline>
<outline text="General" title="General"><outline type="rss" text="F" xmlUrl="https://f.example/rss" htmlUrl=""/></outline>
</body></opml>"""


def test_opml_small_counts():
    r = parse_opml(SMALL)
    assert r["categories"] == 2
    assert r["feeds"] == 3
    assert r["unique_urls"] == 2


def test_opml_roundtrip_export():
    r = parse_opml(SMALL)
    out = export_opml(r["entries"])
    r2 = parse_opml(out)
    assert r2["feeds"] == 3 and r2["unique_urls"] == 2


def test_opml_six_category_fixture_counts():
    # Generic fixture (no personal OPML file): counts come from real parsing.
    r = parse_opml(SIX_CATEGORIES)
    assert r["categories"] == 6
    assert r["feeds"] == 6
    assert r["unique_urls"] == 6
    assert all(e["url"].startswith("http") for e in r["entries"])
