"""Ingestion writer: RawItem -> normalize -> enrich -> Paper rows.

This is the write path ``poll_sources`` feeds when a DB session is given
(``ingestion/scheduler.py``): fetch produces RawItems, dedup drops
already-seen ones, and this module turns the survivors into stored Papers.
It is also the single place enrichment runs: a paper missing journal /
authors / abstract gets one best-effort fill from its DOI before the row
is written, and the fill source is persisted as ``Paper.enriched_from``.

Failure policy: a paper that cannot be stored (empty title, bad row) is
counted as skipped, never fatal to the run; an enrichment failure is
swallowed inside ``enrich_paper_dict`` and the paper is stored with the
fields its source supplied. The caller owns the session; this module
commits once at the end of :func:`ingest_items`.
"""
from __future__ import annotations

from adapters.base import RawItem
from enrichment.enrich import enrich_paper_dict
from models import Paper, PaperAuthor, PaperStatus
from normalization.normalize import normalize


def _needs_enrichment(d: dict) -> bool:
    return bool(d.get("doi")) and any(not d.get(f) for f in ("journal_name", "authors", "abstract"))


def store_paper(db, d: dict) -> tuple[Paper | None, bool]:
    """Insert one normalised paper dict. Returns (paper, is_new).

    DOI dedup: a row with the same DOI already stored is returned as-is
    (``is_new=False``) instead of inserting a duplicate. A dict with no
    usable title is skipped (``(None, False)``) — a title is the one
    field ingestion never invents. Authors are stored as PaperAuthor rows
    in source order. Flushes; the caller commits.
    """
    title = (d.get("title") or "").strip()
    if not title:
        return None, False
    doi = d.get("doi") or None
    if doi:
        existing = db.query(Paper).filter(Paper.doi == doi).first()
        if existing is not None:
            return existing, False
    try:
        status = PaperStatus(d.get("status") or "unknown")
    except ValueError:
        status = PaperStatus.UNKNOWN
    paper = Paper(title=title, abstract=d.get("abstract"),
                  journal_name=d.get("journal_name"),
                  published_date=d.get("published_date"), doi=doi,
                  pmid=d.get("pmid") or None, arxiv_id=d.get("arxiv_id") or None,
                  url=d.get("url") or None, status=status,
                  enriched_from=d.get("enriched_from") or None)
    db.add(paper)
    db.flush()
    for i, name in enumerate(d.get("authors") or []):
        db.add(PaperAuthor(paper_id=paper.id, name=name, position=i))
    db.flush()
    return paper, True


def ingest_items(db, items: list[RawItem], enrich: bool = True,
                 mailto: str = "", max_enrich: int = 8) -> dict:
    """Store a batch of RawItems; returns counts + whether the commit landed.

    Each item is normalised, enriched at most once (only when it has a DOI
    and is missing fields; at most ``max_enrich`` enrichment attempts per
    batch, so a poll run cannot blow the Crossref budget on fill-ins), then
    stored. One bad item is skipped via a savepoint — it never rolls back
    the items stored before it and never fails the run.
    """
    counts = {"stored": 0, "duplicates": 0, "skipped": 0, "enriched": 0,
              "persisted": False}
    enriched_used = 0
    for item in items or []:
        try:
            d = normalize(item)
        except Exception:  # noqa: BLE001 - one bad item must not kill the run
            counts["skipped"] += 1
            continue
        try:
            with db.begin_nested():  # savepoint: a bad row rolls back only itself
                if enrich and _needs_enrichment(d) and enriched_used < max_enrich:
                    enrich_paper_dict(d, mailto=mailto)
                    if d.get("enriched_from"):
                        enriched_used += 1
                        counts["enriched"] += 1
                paper, is_new = store_paper(db, d)
                if paper is None:
                    counts["skipped"] += 1
                elif is_new:
                    counts["stored"] += 1
                else:
                    counts["duplicates"] += 1
        except Exception:  # noqa: BLE001 - per-item failure is a skip, not a crash
            counts["skipped"] += 1
    try:
        db.commit()
        counts["persisted"] = True
    except Exception:  # noqa: BLE001 - commit failure is reported, not raised
        db.rollback()
    return counts
