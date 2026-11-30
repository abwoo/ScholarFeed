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
- irregular plurals: a keyword whose last word is an irregular noun
  (see intelligence/irregular_plurals.json) matches either form, e.g.
  "matrix" matches "matrices" and vice versa.
- trusted_source=True -> no filtering at all. Use it only for a source
  whose feed is already topic-scoped (e.g. a working-paper series feed
  pulled as a whole, such as NBER): re-running the strict title/abstract
  keyword filter on such a pull drops genuinely on-topic papers whose
  titles are short or use field shorthand. Default is False.
"""
from __future__ import annotations

import re

from adapters.base import RawItem
from intelligence.classification import irregular_plural_pair


def _keyword_pattern(keyword: str) -> re.Pattern:
    kw = keyword.strip()
    words = kw.split()
    pair = irregular_plural_pair(words[-1]) if words else None
    if pair is not None:
        # Last word is an irregular noun: match the phrase with either
        # the singular or the plural form, on word boundaries.
        parts = [re.escape(w) for w in words[:-1]]
        parts.append("(?:" + "|".join(re.escape(w) for w in pair) + ")")
        body = r"\s+".join(parts)
        return re.compile(r"\b" + body + r"\b", re.IGNORECASE)
    if len(kw) <= 4 and kw.replace("-", "").isalnum():
        return re.compile(r"\b" + re.escape(kw) + r"\b", re.IGNORECASE)
    return re.compile(re.escape(kw), re.IGNORECASE)


def matches_keywords(item: RawItem, keywords: list[str] | None,
                     trusted_source: bool = False) -> bool:
    """True when the item's title/abstract contains any of the keywords.

    trusted_source=True skips the strict filter: the source feed is
    already topic-scoped, so every item passes.
    """
    if trusted_source:
        return True
    if not keywords:
        return True
    blob = f"{item.title or ''}\n{item.abstract or ''}"
    return any(_keyword_pattern(k).search(blob) for k in keywords if k.strip())


def filter_items_by_keywords(items: list[RawItem],
                             keywords: list[str] | None,
                             trusted_source: bool = False) -> list[RawItem]:
    """Drop items that match none of the keywords; empty keywords = no filtering.

    trusted_source=True returns the items unchanged (see module docstring).
    """
    if trusted_source:
        return list(items)
    if not keywords:
        return list(items)
    return [it for it in items if matches_keywords(it, keywords)]
