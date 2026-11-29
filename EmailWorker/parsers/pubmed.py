"""PubMed / NCBI alert parser.

Real format: NCBI "What's new" / saved-search alerts
(sender ncbi.nlm.nih.gov, subject contains "PubMed"). Each entry links
to https://pubmed.ncbi.nlm.nih.gov/<PMID>/ with title, authors, journal
and publication date, sometimes with an abstract excerpt.

PMID is taken from the article URL; DOI is taken from the mail text only
when present (never invented). Uses the public NCBI E-utilities pattern
only as a data source reference -- this parser
itself only reads the email.
"""
from __future__ import annotations

import re

from ..mime import ParsedEmail
from ..models import PaperDraft
from . import base

NAME = "pubmed"
SOURCE_TYPE = "pubmed_alert"


def can_handle(email: ParsedEmail) -> bool:
    sender = f"{email.from_addr} {email.from_domain}".lower()
    subject = (email.subject or "").lower()
    return "ncbi.nlm.nih.gov" in sender or "nlm.nih.gov" in sender or "pubmed" in subject


def _parse_html(email: ParsedEmail) -> list[PaperDraft]:
    soup = base.soup_or_none(email.html_body)
    if soup is None:
        # bs4 unavailable: stdlib regex fallback so journal/date are not
        # silently lost (this was the root cause of the empty-journal
        # failures). See base.drafts_from_html_blocks.
        return base.drafts_from_html_blocks(email.html_body, "pubmed-result", SOURCE_TYPE)
    drafts: list[PaperDraft] = []
    blocks = soup.select(".pubmed-result")
    if not blocks:
        links = soup.find_all("a", href=re.compile(r"pubmed\.ncbi\.nlm\.nih\.gov/\d+", re.I))
        blocks = [a.parent for a in links]
    for block in blocks:
        link = block.find("a", href=re.compile(r"pubmed", re.I))
        if not link:
            continue
        title = link.get_text(" ", strip=True)
        if len(title) < 5:
            continue
        meta_el = block.select_one(".meta") or block.find(class_=re.compile(r"meta|authors|citation"))
        snippet_el = block.select_one(".abstract") or block.find(class_=re.compile(r"abstract"))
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
        r"(.+?)\n\s*(?:https?://pubmed\.ncbi\.nlm\.nih\.gov/(\d+)/?)",
        text,
    ):
        title = base.clean(m.group(1).splitlines()[-1])
        pmid = m.group(2)
        if len(title) < 5:
            continue
        d = PaperDraft(
            title=title, pmid=pmid, source_type=SOURCE_TYPE,
            source_url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            raw_ref=m.group(0)[:2000],
        )
        drafts.append(d)
    return drafts


def parse(email: ParsedEmail) -> list[PaperDraft]:
    drafts = _parse_html(email)
    return drafts if drafts else _parse_text(email)
