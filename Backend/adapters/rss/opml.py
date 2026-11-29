"""OPML import / export. Counts are computed by real parsing — never hardcoded."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape


def parse_opml(source) -> dict:
    """Accepts an OPML path or XML text. Returns real counts: categories, feeds, deduped URLs.

    source: pathlib.Path/str path to an .opml file, or a str/bytes of OPML XML text.
    """
    if isinstance(source, (str, bytes)) and isinstance(source, str) and source.lstrip().startswith("<"):
        root = ET.fromstring(source)
    elif isinstance(source, bytes):
        root = ET.fromstring(source)
    else:
        root = ET.parse(str(source)).getroot()
    body = root.find("body")
    if body is None:
        return {"categories": 0, "feeds": 0, "unique_urls": 0, "entries": []}
    entries: list[dict] = []
    categories: set[str] = set()

    def walk(node, category=""):
        for e in node.findall("outline"):
            name = e.get("text") or e.get("title") or ""
            if e.get("xmlUrl"):
                entries.append({"name": name, "url": e.get("xmlUrl"),
                                "html_url": e.get("htmlUrl") or "", "category": category})
            else:
                if name:
                    categories.add(name)
                walk(e, name)

    walk(body)
    unique_urls = {e["url"] for e in entries}
    return {"categories": len(categories), "category_names": sorted(categories),
            "feeds": len(entries), "unique_urls": len(unique_urls), "entries": entries}


def export_opml(entries: list[dict], title: str = "ScholarFeed subscriptions") -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<opml version="2.0"><head><title>{escape(title)}</title></head><body>']
    by_cat: dict[str, list[dict]] = {}
    for e in entries:
        by_cat.setdefault(e.get("category", ""), []).append(e)
    for cat, items in sorted(by_cat.items()):
        if cat:
            lines.append(f'<outline text="{escape(cat)}" title="{escape(cat)}">')
        for it in items:
            lines.append(f'<outline type="rss" text="{escape(it.get("name", ""))}" '
                         f'title="{escape(it.get("name", ""))}" '
                         f'xmlUrl="{escape(it.get("url", ""))}" htmlUrl="{escape(it.get("html_url", ""))}"/>')
        if cat:
            lines.append("</outline>")
    lines.append("</body></opml>")
    return "\n".join(lines)
