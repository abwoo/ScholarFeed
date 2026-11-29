"""Relevance scoring against the user's 520 keywords / research interests.

Score = weighted keyword hits in title (x3) + abstract (x1), normalised to 0-1 by
the strongest plausible hit count; cluster weights come from ResearchInterest rows.
No ML model is implied; this is a transparent lexical scorer the user can audit.
"""
from __future__ import annotations

import re

TITLE_WEIGHT = 3.0
ABSTRACT_WEIGHT = 1.0


def score_paper(title: str, abstract: str | None, keywords: list[dict]) -> tuple[float, list[str]]:
    """keywords: [{keyword, cluster, weight}]. Returns (score 0-1, matched keywords)."""
    title_l = (title or "").lower()
    abstract_l = (abstract or "").lower()
    matched: list[str] = []
    raw = 0.0
    for kw in keywords:
        k = kw["keyword"].lower().strip()
        if not k:
            continue
        w = float(kw.get("weight", 1.0))
        hits = 0
        if re.search(rf"\b{re.escape(k)}\b", title_l):
            raw += TITLE_WEIGHT * w
            hits += 1
        if abstract_l and re.search(rf"\b{re.escape(k)}\b", abstract_l):
            raw += ABSTRACT_WEIGHT * w
            hits += 1
        if hits:
            matched.append(kw["keyword"])
    # Normalise: a paper hitting ~4 title keywords at weight 1 scores ~1.0
    score = min(raw / 12.0, 1.0)
    return round(score, 3), matched
