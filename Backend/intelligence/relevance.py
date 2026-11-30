"""Relevance scoring against the user's keywords / research interests.

Score = weighted keyword hits in title (x3) + abstract (x1), normalised to 0-1 by
the strongest plausible hit count; cluster weights come from ResearchInterest rows.
No ML model is implied; this is a transparent lexical scorer the user can audit.

Ranking (rank_papers): relevance first, then recency. A missing
published_date costs nothing: the effective date falls back to the
ingest/fetch time, and finally to now. Some feeds carry no dates at
all (e.g. the NBER working-paper RSS), and a missing date is not
evidence of staleness — the item was only just fetched — so undated
papers must not sink to the bottom of the ranking on that account.
"""
from __future__ import annotations

import datetime as dt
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


# ---------------------------------------------------------------------------
# Ranking: relevance first, recency second — missing date costs nothing
# ---------------------------------------------------------------------------

def _coerce_datetime(value) -> dt.datetime | None:
    """datetime/date/ISO string -> aware UTC datetime, else None."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
    if isinstance(value, dt.date):
        return dt.datetime(value.year, value.month, value.day,
                           tzinfo=dt.timezone.utc)
    if isinstance(value, str):
        try:
            parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
    return None


def effective_date(paper: dict, now: dt.datetime | None = None) -> dt.datetime:
    """Date used for recency ranking: published_date, else the time the
    item was ingested/fetched, else `now`.

    A paper with no published_date is treated as freshly fetched, not
    as old: undated feeds (e.g. NBER RSS) list their most recent items,
    so "no date" carries no staleness signal and must not demote the
    paper. `now` is injectable so ranking is testable without the clock.
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    for key in ("published_date", "ingested_at", "fetched_at"):
        parsed = _coerce_datetime(paper.get(key))
        if parsed is not None:
            return parsed
    return now


def rank_papers(papers: list[dict], now: dt.datetime | None = None) -> list[dict]:
    """Sort by relevance desc, then by effective date desc.

    Stable sorts, so within equal relevance the fresher paper comes
    first — and an undated paper (effective date = fetch time) ranks
    with the fresh items, not at the bottom. Returns a new list.
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    by_date = sorted(papers, key=lambda p: effective_date(p, now), reverse=True)
    return sorted(by_date, key=lambda p: p.get("relevance_score") or 0, reverse=True)
