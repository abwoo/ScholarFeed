"""Springer Nature table-of-contents parser.

Real format: TOC / new-issue alert mail from link.springer.com or
nature.com (sender springer.com / nature.com, subject "Table of
Contents"). Each entry links to link.springer.com/article/<doi> or
nature.com/articles/<slug>, with authors and (usually) a DOI in the URL.
No paywall bypass: only the mail's own links/metadata are used.
"""
from __future__ import annotations

import re

from ..mime import ParsedEmail
from ..models import PaperDraft
from . import base

NAME = "springer_nature_toc"
SOURCE_TYPE = "springer_nature_toc"


def can_handle(email: ParsedEmail) -> bool:
    sender = f"{email.from_addr} {email.from_domain}".lower()
    subject = (email.subject or "").lower()
    body = f"{email.text_body} {email.html_body}".lower()
    return (
        ("springer.com" in sender or "nature.com" in sender)
        and ("table of contents" in subject or "new issue" in subject
             or "link.springer.com" in body or "nature.com/articles" in body)
    ) or ("table of contents" in subject and ("springer" in body or "nature" in body))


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
        links = soup.find_all("a", href=re.compile(r"link\.springer\.com/article|nature\.com/articles", re.I))
        blocks = [a.parent for a in links]
    for block in blocks:
        link = block.find("a", href=re.compile(r"springer\.com|nature\.com", re.I))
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
    for m in re.finditer(
        r"(.+?)\n\s*(https?://(?:link\.springer\.com/article|www\.nature\.com/articles)/\S+)",
        text,
    ):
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
