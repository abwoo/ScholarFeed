"""Scopus alert parser.

LIMITATION (honest, do not remove): this parser only reads Scopus
*alert emails* (sender scopus.com, subject contains "Scopus"). The
Scopus API needs institutional authorization / an API key, which has
NOT been verified for this user; no API call is made here and none is
assumed to work. If API access is wanted later, the user must supply
an institutional key / confirm Elsevier API access first.

Real alert format: each entry has a title link (scopus.com record or
doi.org), authors, source title, and publication year.
"""
from __future__ import annotations

import re

from ..mime import ParsedEmail
from ..models import PaperDraft
from . import base

NAME = "scopus"
SOURCE_TYPE = "scopus_alert"

# Scopus API: NOT verified -- institutional authorization required.
# See README.md "What the user still needs to provide".
SCOPUS_API_STATUS = "unverified: requires institutional authorization / API key"


def can_handle(email: ParsedEmail) -> bool:
    sender = f"{email.from_addr} {email.from_domain}".lower()
    subject = (email.subject or "").lower()
    body = f"{email.text_body} {email.html_body}".lower()
    return "scopus.com" in sender or "scopus" in subject or "scopus alert" in body


def _parse_html(email: ParsedEmail) -> list[PaperDraft]:
    soup = base.soup_or_none(email.html_body)
    if soup is None:
        return []
    drafts: list[PaperDraft] = []
    blocks = soup.select(".scopus-result")
    if not blocks:
        links = soup.find_all("a", href=re.compile(r"scopus\.com|doi\.org", re.I))
        blocks = [a.parent for a in links]
    for block in blocks:
        link = block.find("a", href=True)
        if not link:
            continue
        title = link.get_text(" ", strip=True)
        if len(title) < 5:
            continue
        meta_el = block.select_one(".meta") or block.find(class_=re.compile(r"meta|authors|source"))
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
    for m in re.finditer(r"Title:\s*(.+)", text):
        title = base.clean(m.group(1))
        if len(title) < 5:
            continue
        tail = text[m.end(): m.end() + 600]
        authors_m = re.search(r"Authors?:\s*(.+)", tail)
        journal_m = re.search(r"Source:?\s*(.+)", tail)
        drafts.append(PaperDraft(
            title=title,
            authors=base.clean(authors_m.group(1)) if authors_m else "",
            journal=base.clean(journal_m.group(1)) if journal_m else "",
            doi=base.find_doi(tail),
            source_type=SOURCE_TYPE,
            raw_ref=text[m.start(): m.end() + 600][:2000],
        ))
    return drafts


def parse(email: ParsedEmail) -> list[PaperDraft]:
    drafts = _parse_html(email)
    return drafts if drafts else _parse_text(email)
