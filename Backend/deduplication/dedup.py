"""Dedup: DOI / PMID / arXiv ID exact match first; otherwise title + author + year
similarity. Preprint vs published are linked via PaperVersion, never merged/deleted.

Similarity: normalised title token Jaccard + author overlap + same year. Thresholds
are conservative (0.85 title) so distinct papers are not collapsed.
"""
from __future__ import annotations

import os
import re

try:
    from rapidfuzz.fuzz import token_set_ratio
except ImportError:  # fallback when rapidfuzz is unavailable (tests / minimal env)
    from difflib import SequenceMatcher

    def token_set_ratio(a: str, b: str) -> float:
        return SequenceMatcher(None, a, b).ratio() * 100

STOP = set("the a an of and in on for to with from by using via based novel new study".split())
WORD = re.compile(r"[a-z0-9]+")

# Title-similarity scan pool (2026-11-30, D group): how many most-recently
# stored papers `ingestion/writer.py` scans for reworded duplicates.
# Default 2000 (was 500). Configurable without a code change via the
# DEDUP_SCAN_POOL environment variable, e.g. DEDUP_SCAN_POOL=5000.
# This is NOT full coverage: a reworded duplicate older than the pool
# still slips through as a second row. Exact-ID dedup (DOI / PMID /
# arXiv ID) is a separate, unbounded database lookup and still catches
# those — see `store_paper`. Invalid values (non-numeric, <= 0) fall
# back to the default instead of crashing the ingest run.
DEFAULT_DEDUP_SCAN_POOL = 2000
# Upper bound: the pool is loaded whole into memory by
# `ingestion/writer.py` (`.limit(pool).all()`), so an unbounded value
# (e.g. DEDUP_SCAN_POOL=100000000) would OOM the ingest run. The clamp
# keeps a typo / hostile value from turning a config knob into a crash;
# exact-ID dedup is unbounded and unaffected.
MAX_DEDUP_SCAN_POOL = 20000
DEDUP_SCAN_POOL_ENV_VAR = "DEDUP_SCAN_POOL"


def dedup_scan_pool() -> int:
    """Current title-similarity scan pool size (default 2000, max 20000)."""
    raw = os.environ.get(DEDUP_SCAN_POOL_ENV_VAR)
    if raw is None:
        return DEFAULT_DEDUP_SCAN_POOL
    try:
        value = int(raw.strip())
    except (ValueError, AttributeError):
        return DEFAULT_DEDUP_SCAN_POOL
    if value <= 0:
        return DEFAULT_DEDUP_SCAN_POOL
    return min(value, MAX_DEDUP_SCAN_POOL)


def norm_title(title: str) -> str:
    words = [w for w in WORD.findall(title.lower()) if w not in STOP]
    return " ".join(sorted(set(words)))


def title_similarity(a: str, b: str) -> float:
    """0-100 token-set ratio on normalised titles (RapidFuzz)."""
    return token_set_ratio(norm_title(a), norm_title(b))


def author_overlap(a: list[str], b: list[str]) -> float:
    sa = {x.lower().strip() for x in a}
    sb = {x.lower().strip() for x in b}
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / max(len(sa), len(sb))


def is_duplicate(candidate: dict, existing: dict,
                 title_threshold: float = 85.0) -> tuple[bool, str]:
    """candidate/existing are normalised Paper dicts. Returns (is_dup, reason)."""
    for key in ("doi", "pmid", "arxiv_id"):
        if candidate.get(key) and candidate.get(key) == existing.get(key):
            return True, f"exact {key} match"
    # Distinct persistent identifiers prove distinct papers: two records that
    # both carry a DOI (or PMID / arXiv ID) and disagree on it must never be
    # merged, however similar the titles look. (Real case, 2026-11-30 AI for
    # Science validation: two Nature Machine Intelligence protein papers,
    # DOIs .../s42256-026-01330-9 vs .../s42256-026-01329-2, different authors,
    # were collapsed by title similarity 88 + same year alone.)
    for key in ("doi", "pmid", "arxiv_id"):
        if candidate.get(key) and existing.get(key) and candidate[key] != existing[key]:
            return False, ""
    # Preprint vs published version of the same work: one side carries only
    # an arXiv ID (no DOI/PMID), the other only a DOI/PMID (no arXiv ID).
    # These are linked via PaperVersion (link_versions), never merged —
    # without this guard a near-identical title + same year + shared
    # authors would collapse the preprint into the published record below.
    cand_preprint_only = bool(candidate.get("arxiv_id")) and not candidate.get("doi") and not candidate.get("pmid")
    ex_preprint_only = bool(existing.get("arxiv_id")) and not existing.get("doi") and not existing.get("pmid")
    cand_published_only = bool(candidate.get("doi") or candidate.get("pmid")) and not candidate.get("arxiv_id")
    ex_published_only = bool(existing.get("doi") or existing.get("pmid")) and not existing.get("arxiv_id")
    if (cand_preprint_only and ex_published_only) or (ex_preprint_only and cand_published_only):
        return False, "preprint/published version pair — link, do not merge"
    sim = title_similarity(candidate.get("title", ""), existing.get("title", ""))
    same_year = (candidate.get("published_date") and existing.get("published_date")
                 and candidate["published_date"].year == existing["published_date"].year)
    overlap = author_overlap(candidate.get("authors", []), existing.get("authors", []))
    # Title similarity alone + same year is not enough: same-year papers on
    # the same topic routinely share most title words. Require author overlap,
    # unless the titles are near-identical (>= 95) in the same year.
    if sim >= title_threshold and ((same_year and overlap >= 0.5) or (same_year and sim >= 95)):
        return True, f"title similarity {sim:.0f} + year/author match"
    return False, ""


def link_versions(preprint: dict, published: dict) -> dict:
    """Build the PaperVersion link between a preprint and its published version."""
    return {"preprint_doi_or_arxiv": preprint.get("arxiv_id") or preprint.get("doi"),
            "published_doi": published.get("doi"),
            "relation": "preprint_of",
            "note": "linked, not merged: both records are kept"}
