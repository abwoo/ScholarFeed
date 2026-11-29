"""Topic filtering before ingest/digest.

Bulk endpoints such as bioRxiv's /details return a whole time window
unfiltered: every recent preprint comes back, so keyword screening must
happen *before* items are stored or put in a digest, not after. A single
loose word (e.g. "neural") is not enough — in the 2026-11-30 EEG/BCI
validation it let through a breast-cancer survival model and a tumour
cell-migration resource, neither of which mentions EEG at all.

Rules (generic — callers pass their own keyword list; nothing about any
particular topic is baked in here):
- keywords empty/None -> no filtering, return the items unchanged.
- an item matches if ANY keyword occurs in its title or abstract.
- short acronyms (<= 4 chars, e.g. "EEG", "BCI") match on word boundaries
  only, so "EEG" does not match inside another word; longer phrases match
  as case-insensitive substrings.
"""
from __future__ import annotations

import re

from adapters.base import RawItem


def _keyword_pattern(keyword: str) -> re.Pattern:
    kw = keyword.strip()
    if len(kw) <= 4 and kw.replace("-", "").isalnum():
        return re.compile(r"\b" + re.escape(kw) + r"\b", re.IGNORECASE)
    return re.compile(re.escape(kw), re.IGNORECASE)


def matches_keywords(item: RawItem, keywords: list[str] | None) -> bool:
    """True when the item's title/abstract contains any of the keywords."""
    if not keywords:
        return True
    blob = f"{item.title or ''}\n{item.abstract or ''}"
    return any(_keyword_pattern(k).search(blob) for k in keywords if k.strip())


def filter_items_by_keywords(items: list[RawItem],
                             keywords: list[str] | None) -> list[RawItem]:
    """Drop items that match none of the keywords; empty keywords = no filtering."""
    if not keywords:
        return list(items)
    return [it for it in items if matches_keywords(it, keywords)]
