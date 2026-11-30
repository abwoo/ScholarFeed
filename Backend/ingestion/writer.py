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

from sqlalchemy.orm import selectinload

from adapters.base import RawItem
from deduplication.dedup import dedup_scan_pool, is_duplicate, link_versions
from enrichment.enrich import enrich_paper_dict
from models import Paper, PaperAuthor, PaperStatus, PaperVersion
from normalization.normalize import normalize


def _needs_enrichment(d: dict) -> bool:
    return bool(d.get("doi")) and any(not d.get(f) for f in ("journal_name", "authors", "abstract"))


def _existing_as_dict(p: Paper) -> dict:
    return {"title": p.title, "authors": [a.name for a in p.authors],
            "doi": p.doi, "pmid": p.pmid, "arxiv_id": p.arxiv_id,
            "published_date": p.published_date}


def _load_title_pool(db) -> list[Paper]:
    """The dedup scan pool, fetched once with authors eager-loaded
    (one query), so a batch does not re-query the pool per paper."""
    return (db.query(Paper).options(selectinload(Paper.authors))
            .order_by(Paper.id.desc()).limit(dedup_scan_pool()).all())


def _find_title_match(db, d: dict, pool: list[Paper] | None = None) -> tuple[Paper | None, str, bool]:
    """Title-similarity pass over recently stored papers.

    Returns (existing, reason, is_version_pair). ``is_version_pair`` is
    True only when is_duplicate reports the preprint/published guard
    reason — the two records are the same work in two versions and must
    be LINKED via PaperVersion, never merged. A plain True from
    is_duplicate means a reworded duplicate: the caller returns the
    existing row as a duplicate instead of inserting.

    The pool is the `dedup_scan_pool()` most recently stored papers
    (default 2000, configurable via the DEDUP_SCAN_POOL environment
    variable): title similarity needs a scan, and this reader's library
    is personal-scale. A paper older than the pool can slip through as
    a second row when it has no DOI/PMID/arXiv ID to match on — DOI
    exact dedup above still catches the common case, and the pool bound
    keeps every ingest O(pool) instead of O(library). Raising the pool
    costs one wider indexed query per ingest; it does not make coverage
    total, so do not claim it does.
    """
    if pool is None:
        pool = _load_title_pool(db)
    version_pair: Paper | None = None
    for existing in pool:
        dup, reason = is_duplicate(d, _existing_as_dict(existing))
        if dup:
            return existing, reason, False
        if reason == "preprint/published version pair — link, do not merge":
            # Keep scanning: a later row in the pool may be a true
            # duplicate, which outranks a version link.
            if version_pair is None:
                version_pair = existing
    if version_pair is not None:
        return version_pair, "preprint/published version pair — link, do not merge", True
    return None, "", False


def _link_versions(db, new_paper: Paper, existing: Paper) -> None:
    """Persist the preprint/published association both ways.

    Both Paper rows are kept (never merged, never deleted); each gets a
    PaperVersion row naming the other version, so either paper's
    ``versions`` list shows the link. ``link_versions`` decides the
    relation shape (preprint id vs published DOI); the rows below are
    its persisted form.
    """
    new_is_preprint = bool(new_paper.arxiv_id) and not new_paper.doi and not new_paper.pmid
    preprint, published = (new_paper, existing) if new_is_preprint else (existing, new_paper)
    link = link_versions(_existing_as_dict(preprint), _existing_as_dict(published))
    db.add(PaperVersion(paper_id=preprint.id, version_kind="published",
                        identifier=link["published_doi"], url=published.url))
    db.add(PaperVersion(paper_id=published.id, version_kind="preprint",
                        identifier=link["preprint_doi_or_arxiv"], url=preprint.url))
    db.flush()


def store_paper(db, d: dict, pool: list[Paper] | None = None) -> tuple[Paper | None, bool]:
    """Insert one normalised paper dict. Returns (paper, is_new).

    DOI dedup: a row with the same DOI already stored is returned as-is
    (``is_new=False``) instead of inserting a duplicate. After that,
    title similarity (deduplication/dedup.py) runs over recently stored
    papers: a reworded duplicate (similar title + same year + author
    overlap, or near-identical title + same year) is likewise returned
    as the existing row; a preprint/published version pair is inserted
    as its own row AND linked via PaperVersion rows — never merged.
    A dict with no usable title is skipped (``(None, False)``) — a title
    is the one field ingestion never invents. Authors are stored as
    PaperAuthor rows in source order. The discovery source string is
    stamped as Paper.source_id when present. Flushes; the caller commits.
    """
    title = (d.get("title") or "").strip()
    if not title:
        return None, False
    doi = d.get("doi") or None
    if doi:
        existing = db.query(Paper).filter(Paper.doi == doi).first()
        if existing is not None:
            return existing, False
    match, _reason, is_version_pair = _find_title_match(db, d, pool=pool)
    if match is not None and not is_version_pair:
        return match, False
    try:
        status = PaperStatus(d.get("status") or "unknown")
    except ValueError:
        status = PaperStatus.UNKNOWN
    paper = Paper(title=title, abstract=d.get("abstract"),
                  journal_name=d.get("journal_name"),
                  published_date=d.get("published_date"), doi=doi,
                  pmid=d.get("pmid") or None, arxiv_id=d.get("arxiv_id") or None,
                  url=d.get("url") or None, status=status,
                  source_id=d.get("source_id") or None,
                  enriched_from=d.get("enriched_from") or None)
    db.add(paper)
    db.flush()
    for i, name in enumerate(d.get("authors") or []):
        db.add(PaperAuthor(paper_id=paper.id, name=name, position=i))
    db.flush()
    if match is not None and is_version_pair:
        _link_versions(db, paper, match)
    if pool is not None:
        # The batch pool is a snapshot: a paper stored earlier in this
        # batch must be visible to the next item's title match, or
        # within-batch duplicates slip through as second rows.
        pool.append(paper)
    return paper, True


def ingest_items(db, items: list[RawItem], enrich: bool = True,
                 mailto: str = "", max_enrich: int = 8,
                 source_id: str | None = None,
                 limiter=None) -> dict:
    """Store a batch of RawItems; returns counts + whether the commit landed.

    Each item is normalised, enriched at most once (only when it has a DOI
    and is missing fields; at most ``max_enrich`` enrichment attempts per
    batch, so a poll run cannot blow the Crossref budget on fill-ins), then
    stored. ``source_id`` (the SubscriptionSource.source_id string that
    found these items) is stamped on every paper that does not already
    carry one from ``RawItem.extra`` — poll_sources passes it per spec.
    One bad item is skipped via a savepoint — it never rolls back
    the items stored before it and never fails the run.
    """
    counts = {"stored": 0, "duplicates": 0, "skipped": 0, "enriched": 0,
              "persisted": False}
    enriched_used = 0
    # One pool query for the whole batch, reused by every store_paper.
    pool = _load_title_pool(db)
    for item in items or []:
        try:
            d = normalize(item)
        except Exception:  # noqa: BLE001 - one bad item must not kill the run
            counts["skipped"] += 1
            continue
        if source_id and not d.get("source_id"):
            d["source_id"] = source_id
        try:
            with db.begin_nested():  # savepoint: a bad row rolls back only itself
                if enrich and _needs_enrichment(d) and enriched_used < max_enrich:
                    enrich_paper_dict(d, mailto=mailto, limiter=limiter)
                    if d.get("enriched_from"):
                        enriched_used += 1
                        counts["enriched"] += 1
                paper, is_new = store_paper(db, d, pool=pool)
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
