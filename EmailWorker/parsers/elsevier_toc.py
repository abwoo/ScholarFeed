"""Elsevier / ScienceDirect table-of-contents parser.

Real format: TOC / new-issue alert mail from elsevier.com /
sciencedirect.com. Each entry links to a ScienceDirect article page or
a doi.org link, with authors and journal. Only the mail's own
links/metadata are used; no paywall bypass.
"""
from __future__ import annotations

import re

from ..mime import ParsedEmail
from ..models import PaperDraft
from . import base

NAME = "elsevier_toc"
SOURCE_TYPE = "elsevier_toc"


def can_handle(email: ParsedEmail) -> bool:
    sender = f"{email.from_addr} {email.from_domain}".lower()
    subject = (email.subject or "").lower()
    body = f"{email.text_body} {email.html_body}".lower()
    return (
        ("elsevier.com" in sender or "sciencedirect.com" in sender)
        and ("table of contents" in subject or "new issue" in subject
             or "sciencedirect.com" in body or "linkinghub.elsevier.com" in body)
    ) or ("sciencedirect" in body and "table of contents" in subject)


def _parse_html(email: ParsedEmail) -> list[PaperDraft]:
    soup = base.soup_or_none(email.html_body)
    if soup is None:
        # bs4 unavailable: stdlib regex fallback so journal/date are not
        # silently lost (this was the root cause of the empty-journal
        # failures). See base.drafts_from_html_blocks.
        return base.drafts_from_html_blocks(email.html_body, "toc-article", SOURCE_TYPE)
    drafts: list[PaperDraft] = []
    blocks = soup.select(".toc-article")
    if not blocks:
        links = soup.find_all("a", href=re.compile(r"sciencedirect\.com/science/article|doi\.org/10\.", re.I))
        blocks = [a.parent for a in links]
    for block in blocks:
        link = block.find("a", href=True)
        if not link:
            continue
        title = link.get_text(" ", strip=True)
        if len(title) < 5:
            continue
        meta_el = block.select_one(".meta") or block.find(class_=re.compile(r"meta|authors"))
        meta = meta_el.get_text(" ", strip=True) if meta_el else ""
        drafts.append(
            base.draft_from_block(
                title=title,
                source_type=SOURCE_TYPE,
                source_url=link.get("href", ""),
                meta=meta,
                raw_ref=block.get_text(" ", strip=True),
            )
        )
    return drafts


def _parse_text(email: ParsedEmail) -> list[PaperDraft]:
    text = email.body_text
    drafts: list[PaperDraft] = []
    for m in re.finditer(r"(.+?)\n\s*(https?://(?:www\.sciencedirect\.com/science/article|doi\.org)/\S+)", text):
        title = base.clean(m.group(1).splitlines()[-1])
        if len(title) < 5:
            continue
        drafts.append(PaperDraft(
            title=title, source_type=SOURCE_TYPE, source_url=m.group(2).rstrip(".,)"),
            doi=base.find_doi(m.group(2)), raw_ref=m.group(0)[:2000],
        ))
    return drafts


def parse(email: ParsedEmail) -> list[PaperDraft]:
    drafts = _parse_html(email)
    return drafts if drafts else _parse_text(email)
