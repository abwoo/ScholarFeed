"""IEEE alert parser (IEEE Xplore alerts / "What's new").

Real format: alert mail from ieee.org. Each entry links to
ieeexplore.ieee.org/document/<id> (or /abstract/document/<id>), with
authors, publication title and date. Only the mail's own links/metadata
are used; no paywall bypass, no scraping of ieeexplore pages.
"""
from __future__ import annotations

import re

from ..mime import ParsedEmail
from ..models import PaperDraft
from . import base

NAME = "ieee_alert"
SOURCE_TYPE = "ieee_alert"


def can_handle(email: ParsedEmail) -> bool:
    sender = f"{email.from_addr} {email.from_domain}".lower()
    subject = (email.subject or "").lower()
    body = f"{email.text_body} {email.html_body}".lower()
    return (
        "ieee.org" in sender
        or "ieee" in subject
        or "ieeexplore.ieee.org" in body
    )


def _parse_html(email: ParsedEmail) -> list[PaperDraft]:
    soup = base.soup_or_none(email.html_body)
    if soup is None:
        # bs4 unavailable: stdlib regex fallback so journal/date are not
        # silently lost (this was the root cause of the empty-journal
        # failures). See base.drafts_from_html_blocks.
        return base.drafts_from_html_blocks(email.html_body, "ieee-result", SOURCE_TYPE)
    drafts: list[PaperDraft] = []
    blocks = soup.select(".ieee-result")
    if not blocks:
        links = soup.find_all("a", href=re.compile(r"ieeexplore\.ieee\.org/document", re.I))
        blocks = [a.parent for a in links]
    for block in blocks:
        link = block.find("a", href=re.compile(r"ieee\.org", re.I))
        if not link:
            continue
        title = link.get_text(" ", strip=True)
        if len(title) < 5:
            continue
        meta_el = block.select_one(".meta") or block.find(class_=re.compile(r"meta|authors"))
        snippet_el = block.select_one(".abstract")
        meta = meta_el.get_text(" ", strip=True) if meta_el else ""
        snippet = snippet_el.get_text(" ", strip=True) if snippet_el else ""
        drafts.append(
            base.draft_from_block(
                title=title,
                source_type=SOURCE_TYPE,
                source_url=link.get("href", ""),
                meta=meta,
                snippet=snippet,
                raw_ref=block.get_text(" ", strip=True),
            )
        )
    return drafts


def _parse_text(email: ParsedEmail) -> list[PaperDraft]:
    text = email.body_text
    drafts: list[PaperDraft] = []
    for m in re.finditer(
        r"(.+?)\n\s*(https?://ieeexplore\.ieee\.org/(?:abstract/)?document/\d+/?)",
        text,
    ):
        title = base.clean(m.group(1).splitlines()[-1])
        if len(title) < 5:
            continue
        drafts.append(PaperDraft(
            title=title, source_type=SOURCE_TYPE, source_url=m.group(2).rstrip(".,)"),
            raw_ref=m.group(0)[:2000],
        ))
    return drafts


def parse(email: ParsedEmail) -> list[PaperDraft]:
    drafts = _parse_html(email)
    return drafts if drafts else _parse_text(email)
