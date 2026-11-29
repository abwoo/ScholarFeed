import pathlib

from adapters.rss.opml import export_opml, parse_opml

SMALL = """<?xml version="1.0"?><opml version="2.0"><head><title>t</title></head><body>
<outline text="EEG" title="EEG"><outline type="rss" text="A" xmlUrl="https://a.example/feed.xml" htmlUrl="https://a.example/"/>
<outline type="rss" text="A dup" xmlUrl="https://a.example/feed.xml" htmlUrl="https://a.example/"/></outline>
<outline text="AI" title="AI"><outline type="rss" text="B" xmlUrl="https://b.example/rss" htmlUrl=""/></outline>
</body></opml>"""

V2 = pathlib.Path("/home/hatch/workspace/literature-subscriptions/feedflow-audit/FeedFlow_Usable_v2.opml")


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


def test_opml_real_v2_file_counts_are_real():
    # Counts come from real parsing; only structural invariants are asserted (no hardcoded 367).
    r = parse_opml(V2)
    assert r["categories"] == 6
    assert r["feeds"] > 300
    assert 0 < r["unique_urls"] <= r["feeds"]
    assert all(e["url"].startswith("http") for e in r["entries"])
