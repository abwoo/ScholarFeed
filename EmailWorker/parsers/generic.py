"""Generic fallback parser: nothing is ever silently dropped.

For mail no other parser recognizes:
- If the mail contains DOI links, emit one PaperDraft per distinct DOI
  (title from the link text when usable, otherwise "未识别标题（需手动纠正）").
- Otherwise emit exactly one draft carrying the subject as title and the
  full plain-text body as raw_ref / abstract_snippet, so a human can
  correct it via corrections.py.

source_type is always "generic"; source_url is "" unless a DOI/URL was found.
"""
from __future__ import annotations

import re

from ..mime import ParsedEmail, extract_links
from ..models import PaperDraft
from . import base

NAME = "generic"
SOURCE_TYPE = "generic"


def can_handle(email: ParsedEmail) -> bool:
    return True  # fallback: handles everything


def parse(email: ParsedEmail) -> list[PaperDraft]:
    text = email.body_text
    raw = text[:4000]
    drafts: list[PaperDraft] = []

    # One draft per distinct DOI found in links or body text.
    seen: set[str] = set()
    for link in extract_links(email.html_body):
        doi = base.find_doi(link["href"])
        if doi and doi not in seen:
            seen.add(doi)
            drafts.append(PaperDraft(
                title=base.clean(link["text"]) or "未识别标题（需手动纠正）",
                doi=doi,
                source_url=link["href"],
                source_type=SOURCE_TYPE,
                raw_ref=raw,
            ))
    for doi in base.DOI_RE.findall(text):
        doi_clean = doi.rstrip(".,);]")
        if doi_clean not in seen:
            seen.add(doi_clean)
            drafts.append(PaperDraft(
                title="未识别标题（需手动纠正）",
                doi=doi_clean,
                source_url=f"https://doi.org/{doi_clean}",
                source_type=SOURCE_TYPE,
                raw_ref=raw,
            ))
    if drafts:
        return drafts

    subject = base.clean(email.subject) or "未识别邮件（需手动纠正）"
    snippet = re.sub(r"\s+", " ", text).strip()[:500]
    return [PaperDraft(
        title=subject,
        abstract_snippet=snippet,
        source_type=SOURCE_TYPE,
        raw_ref=raw,
    )]
