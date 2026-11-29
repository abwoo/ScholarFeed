"""Google Scholar Alert parser.

Real format (from Google Scholar alert mail, sender
scholaralerts-noreply@google.com, subject contains "Scholar Alert"):
each result is a title link, followed by an author/journal/year line and
a snippet, plus "Cited by N / Related articles" links.

This parser splits ONE alert email into N PaperDrafts -- one per result.
It never scrapes scholar.google.com pages; it only parses the email the
user already received. Scholar alerts carry no DOI, so doi stays "" unless
the mail text itself contains one.

Parsing strategy: structured blocks first (h3 > a, or .scholar-result
divs), then a plain-text fallback that splits on title-like lines.
"""
from __future__ import annotations

import re

from ..mime import ParsedEmail
from ..models import PaperDraft
from . import base

NAME = "scholar"
SOURCE_TYPE = "scholar_alert"


def can_handle(email: ParsedEmail) -> bool:
    sender = f"{email.from_addr} {email.from_domain}".lower()
    subject = (email.subject or "").lower()
    return (
        "scholaralerts" in sender
        or "scholar alert" in subject
        or "google scholar" in subject
    )


def _parse_html(email: ParsedEmail) -> list[PaperDraft]:
    soup = base.soup_or_none(email.html_body)
    if soup is None:
        return []
    drafts: list[PaperDraft] = []
    # Preferred: explicit result blocks.
    blocks = soup.select(".scholar-result")
    if not blocks:
        # Fallback: every h3 containing a link is one result.
        blocks = [h3.parent for h3 in soup.find_all("h3") if h3.find("a", href=True)]
    for block in blocks:
        link = block.find("a", href=True)
        if not link:
            continue
        title = link.get_text(" ", strip=True)
        if len(title) < 5:
            continue
        meta_el = block.select_one(".gs_a") or block.find(class_=re.compile(r"gs_a"))
        snippet_el = block.select_one(".gs_rs") or block.find(class_=re.compile(r"gs_rs"))
        meta = meta_el.get_text(" ", strip=True) if meta_el else ""
        snippet = snippet_el.get_text(" ", strip=True) if snippet_el else ""
        if not meta:
            # Next text node after the title often holds authors/journal.
            nxt = link.find_parent("h3")
            if nxt is not None:
                sib = nxt.find_next_sibling()
                if sib is not None:
                    meta = sib.get_text(" ", strip=True)
        raw = block.get_text(" ", strip=True)
        drafts.append(
            base.draft_from_block(
                title=title,
                source_type=SOURCE_TYPE,
                source_url=link.get("href", ""),
                meta=meta,
                snippet=snippet,
                raw_ref=raw,
            )
        )
    return drafts


def _parse_text(email: ParsedEmail) -> list[PaperDraft]:
    """Plain-text fallback: Scholar text alerts separate results with
    blank lines; a result starts with a title line followed by an
    authors/journal line."""
    text = email.body_text
    if not text:
        return []
    drafts: list[PaperDraft] = []
    chunks = [c.strip() for c in re.split(r"\n\s*\n", text) if c.strip()]
    for chunk in chunks:
        lines = [ln.strip() for ln in chunk.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        if any(k in lines[0].lower() for k in ("scholar alert", "unsubscribe", "google scholar")):
            continue
        title = lines[0]
        meta = lines[1] if len(lines) > 1 else ""
        snippet = " ".join(lines[2:]) if len(lines) > 2 else ""
        if len(title) < 5 or title.lower().startswith(("cited by", "related articles")):
            continue
        drafts.append(
            base.draft_from_block(
                title=title, source_type=SOURCE_TYPE, meta=meta,
                snippet=snippet, raw_ref=chunk,
            )
        )
    return drafts


def parse(email: ParsedEmail) -> list[PaperDraft]:
    drafts = _parse_html(email)
    if drafts:
        return drafts
    return _parse_text(email)
