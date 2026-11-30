"""Regression tests for real-world dedup (synthetic data only).

Covers the three dedup paths exercised by the 2026-11-30 three-round
validation re-run (see Documentation/validation-dedup-real.md):
  1. exact-ID dedup (DOI / arXiv ID, including case and URL-form variants),
  2. title-similarity dedup (reworded title + same year + author overlap),
  3. preprint/published version association: a preprint-only record and a
     published-only record for the same work must be LINKED via
     link_versions, never merged — even with a near-identical title, the
     same year and shared authors, and even when both sides carry
     different DOIs.

All fixtures are synthetic; no real paper titles, DOIs or author names
from the private validation pools are used here.
"""
import datetime as dt

from adapters.base import RawItem
from deduplication.dedup import is_duplicate, link_versions
from ingestion.dedup_preprocess import batch_dedup

D = dt.datetime(2026, 11, 25, tzinfo=dt.timezone.utc)


def _paper(title, authors=("Jane Doe", "John Smith"), doi=None, pmid=None,
           arxiv_id=None, year=2026):
    return {"title": title, "authors": list(authors), "doi": doi,
            "pmid": pmid, "arxiv_id": arxiv_id,
            "published_date": D.replace(year=year)}


def test_doi_dedup_ignores_case_and_url_form():
    a = _paper("Synthetic title one", doi="10.1000/SYNTH-001")
    b = _paper("A completely different title", doi="https://doi.org/10.1000/synth-001")
    # is_duplicate compares raw strings, so normalise the way ingestion does:
    from ingestion.dedup_preprocess import clean_doi
    a = dict(a, doi=clean_doi(a["doi"]))
    b = dict(b, doi=clean_doi(b["doi"]))
    dup, reason = is_duplicate(a, b)
    assert dup and "exact doi" in reason


def test_batch_dedup_collapses_doi_variants():
    items = [RawItem(title="Synthetic A", doi="10.1000/SYNTH-001"),
             RawItem(title="Synthetic A again", doi="https://doi.org/10.1000/synth-001"),
             RawItem(title="Synthetic B", doi="10.1000/synth-002")]
    new, dup = batch_dedup(items)
    assert len(new) == 2 and len(dup) == 1


def test_batch_dedup_collapses_arxiv_versions():
    # v1 vs v2 of the same arXiv ID are the same paper, not two papers.
    items = [RawItem(title="Synthetic preprint", arxiv_id="arXiv:2601.00001v1"),
             RawItem(title="Synthetic preprint (revised)", arxiv_id="2601.00001v2"),
             RawItem(title="Another preprint", arxiv_id="2601.00002")]
    new, dup = batch_dedup(items)
    assert len(new) == 2 and len(dup) == 1


def test_title_similarity_merges_rewording_with_author_overlap():
    a = _paper("Decoding imagined movement from EEG with deep networks")
    b = _paper("Deep networks for decoding imagined movement from EEG")
    dup, reason = is_duplicate(a, b)
    assert dup, reason


def test_title_similarity_alone_does_not_merge_without_authors():
    # Same topic, same year, title similarity 94 (in the 85-95 band) — but
    # disjoint authors and below the near-identical bar: distinct papers,
    # keep both. (Similarity >= 95 in the same year merges without authors;
    # that is by design, see test_title_similarity_merges_rewording.)
    a = _paper("Decoding imagined movement from EEG with deep networks",
               authors=("Jane Doe",))
    b = _paper("Attention networks decoding imagined movement from EEG recordings",
               authors=("Alice Roe", "Bob Poe"))
    from deduplication.dedup import title_similarity
    sim = title_similarity(a["title"], b["title"])
    assert 85 <= sim < 95, sim
    assert is_duplicate(a, b)[0] is False


def test_different_dois_never_merge_even_with_identical_title():
    a = _paper("Decoding imagined movement from EEG with deep networks",
               doi="10.1000/synth-101")
    b = _paper("Decoding imagined movement from EEG with deep networks",
               doi="10.1000/synth-102")
    assert is_duplicate(a, b)[0] is False


def test_preprint_and_published_same_work_are_not_merged():
    # Preprint-only (arXiv ID, no DOI) vs published-only (DOI, no arXiv ID):
    # near-identical title, same year, same authors — the classic version
    # pair. Must NOT merge; the caller links them via PaperVersion instead.
    preprint = _paper("Decoding imagined movement from EEG with deep networks",
                      arxiv_id="2601.00001")
    published = _paper("Decoding imagined movement from EEG with deep networks",
                       doi="10.1000/synth-201")
    dup, reason = is_duplicate(preprint, published)
    assert dup is False, reason
    assert is_duplicate(published, preprint)[0] is False


def test_preprint_published_link_keeps_both_records():
    link = link_versions({"arxiv_id": "2601.00001"},
                         {"doi": "10.1000/synth-201"})
    assert link["relation"] == "preprint_of"
    assert link["preprint_doi_or_arxiv"] == "2601.00001"
    assert link["published_doi"] == "10.1000/synth-201"
    assert "not merged" in link["note"]


def test_biorxiv_style_preprint_with_doi_uses_doi_guard():
    # A bioRxiv-style preprint carries its own DOI, so the differing-DOI
    # guard (not the preprint-only rule) is what keeps it separate from a
    # published version with another DOI.
    preprint = _paper("Decoding imagined movement from EEG with deep networks",
                      doi="10.1101/2026.11.01.111111", arxiv_id=None)
    published = _paper("Decoding imagined movement from EEG with deep networks",
                       doi="10.1000/synth-201")
    assert is_duplicate(preprint, published)[0] is False
