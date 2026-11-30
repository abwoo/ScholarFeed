"""RSS 1.0 / RSS 2.0 / Atom / JSON Feed parsing.

Uses feedparser when available, stdlib ElementTree as fallback, so parsing is testable
without network. Uses root-kind detection,
entry counting, latest-date extraction, Atom 'error' responses treated as API_ERROR.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import json
import xml.etree.ElementTree as ET

from adapters.base import RawItem

USER_AGENT = "ScholarFeed/0.1 (academic feed reader; contact via Crossref mailto if set)"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _parse_date(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    s = s.strip()
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        pass
    try:
        d = email.utils.parsedate_to_datetime(s)
        return d if d and d.tzinfo else (d.replace(tzinfo=dt.timezone.utc) if d else None)
    except (ValueError, TypeError):
        return None


def _child_text(el, tag: str) -> str:
    """Text of the first direct child whose local tag matches, or ''."""
    for c in el:
        if _local(c.tag) == tag:
            return "".join(c.itertext()).strip()
    return ""


def parse_feed_bytes(data: bytes) -> tuple[str, list[RawItem]]:
    """Returns (kind, items). kind in rss/atom/rdf/json_feed/not_feed/api_error.

    Journal handling: an item's journal is filled from its own <source> element
    when present (per-item source, e.g. RSS 2.0 <source>), otherwise from the
    feed/channel title. The feed title is the *feed's* publication, not
    necessarily the article's journal (aggregator feeds such as arXiv or a
    Nature subject feed list many journals), so every item records
    extra["feed_title"] and extra["journal_source"] ("item_source" |
    "feed_title") so downstream can tell the two apart instead of treating a
    feed-derived name as article-level metadata.
    """
    text = data.decode("utf-8", errors="replace").lstrip()
    if text.startswith("{"):
        return _parse_json_feed(text)
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return "not_feed", []
    kind = _local(root.tag)
    if kind == "rss":
        channel = next((e for e in root if _local(e.tag) == "channel"), None)
        if channel is None:
            return "not_feed", []
        title = _child_text(channel, "title")
        return "rss", [_entry_to_raw(e, feed_title=title)
                       for e in channel if _local(e.tag) == "item"]
    if kind == "feed":
        entries = [e for e in root if _local(e.tag) == "entry"]
        title = _child_text(root, "title")
        if title.lower() == "error" or (len(entries) == 1 and any(
                _local(e.tag) == "title" and (e.text or "").strip().lower() == "error"
                for e in entries[0])):
            return "api_error", []
        return "atom", [_entry_to_raw(e, feed_title=title) for e in entries]
    if kind == "rdf":
        channel = next((e for e in root if _local(e.tag) == "channel"), None)
        title = _child_text(channel, "title") if channel is not None else ""
        return "rss", [_entry_to_raw(e, feed_title=title)
                       for e in root if _local(e.tag) == "item"]
    return "not_feed", []


def _entry_to_raw(entry, feed_title: str = "") -> RawItem:
    fields: dict[str, str | list[str]] = {}
    authors: list[str] = []
    for e in entry:
        tag = _local(e.tag)
        txt = (e.text or "").strip()
        if tag == "source":
            # RSS 2.0 per-item source publication, e.g. <source url="...">Nature</source>.
            fields.setdefault("source", txt)
        elif tag == "link":
            # Atom links carry the URL in the href attribute (<link href="..."
            # rel="alternate"/>), not in element text; RSS links use text.
            # Without this, every Atom entry (e.g. arXiv API) lost its URL
            # and downstream arxiv_id extraction returned None.
            href = (e.get("href") or "").strip()
            rel = (e.get("rel") or "").strip().lower()
            if href and rel in ("", "alternate"):
                fields.setdefault("link", href)
            elif txt:
                fields.setdefault("link", txt)
        elif tag in ("title", "description", "summary", "doi", "guid"):
            fields.setdefault(tag, txt)
        elif tag in ("pubdate", "published", "updated", "date", "issued"):
            fields.setdefault("published", txt)
        elif tag == "author":
            name = next(("".join(c.itertext()).strip() for c in e if _local(c.tag) == "name"), txt)
            if name:
                authors.append(name)
        elif tag == "creator":
            authors.append(txt)
        elif tag == "content":
            fields.setdefault("description", "".join(e.itertext()).strip())
        elif tag == "encoded":
            # content:encoded — the entry's full body (namespaced tag
            # local name is "encoded"). Kept apart from the abstract so
            # the full-text pipeline can prefer it (ingestion/fulltext.py
            # step (a)); never mistaken for a summary downstream.
            fields.setdefault("content_encoded", "".join(e.itertext()).strip())
    link = fields.get("link") or fields.get("guid")
    # Journal: per-item <source> first; else the feed/channel title, marked as
    # feed-derived so it is never mistaken for article-level journal metadata.
    journal = str(fields["source"]) if fields.get("source") else None
    journal_source = "item_source" if journal else None
    if journal is None and feed_title:
        journal, journal_source = feed_title, "feed_title"
    extra: dict = {}
    if feed_title:
        extra["feed_title"] = feed_title
    if journal_source:
        extra["journal_source"] = journal_source
    if fields.get("content_encoded"):
        extra["content_encoded"] = fields["content_encoded"]
    return RawItem(
        title=str(fields.get("title", "")),
        url=str(link) if link else None,
        abstract=str(fields.get("description") or fields.get("summary") or "") or None,
        authors=authors,
        journal=journal,
        published=_parse_date(str(fields["published"])) if "published" in fields else None,
        doi=str(fields["doi"]) if "doi" in fields else None,
        extra=extra,
    )


def _parse_json_feed(text: str) -> tuple[str, list[RawItem]]:
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        return "not_feed", []
    feed_title = (doc.get("title") or "").strip()
    items = []
    for it in doc.get("items", []):
        authors = []
        for a in it.get("authors", []) or []:
            if isinstance(a, dict):
                authors.append(a.get("name", ""))
            elif isinstance(a, str):
                authors.append(a)
        extra: dict = {}
        if feed_title:
            extra["feed_title"] = feed_title
            extra["journal_source"] = "feed_title"
        items.append(RawItem(
            title=it.get("title", ""), url=it.get("url") or it.get("external_url"),
            abstract=it.get("summary") or it.get("content_text"),
            authors=[a for a in authors if a],
            journal=feed_title or None,
            published=_parse_date(it.get("date_published")),
            extra=extra,
        ))
    return "json_feed", items


def feed_status(items: list[RawItem]) -> str:
    """OK / OK_UNDATED / EMPTY / STALE_REVIEW — thresholds defined in feed_status."""
    if not items:
        return "EMPTY"
    dates = [i.published for i in items if i.published]
    if not dates:
        return "OK_UNDATED"
    latest = max(dates)
    if (dt.datetime.now(dt.timezone.utc) - latest).days > 180:
        return "STALE_REVIEW"
    return "OK"
