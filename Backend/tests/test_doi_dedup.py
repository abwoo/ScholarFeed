import datetime as dt

from adapters.base import RawItem
from deduplication.dedup import is_duplicate, link_versions
from ingestion.dedup_preprocess import batch_dedup, clean_arxiv_id, clean_doi


def test_clean_doi_extracts_and_lowercases():
    assert clean_doi("https://doi.org/10.1038/S41586-026-00001-1") == "10.1038/s41586-026-00001-1"
    assert clean_doi(None) is None


def test_clean_arxiv_strips_version():
    assert clean_arxiv_id("arXiv:2601.00001v2") == "2601.00001"


def test_batch_dedup_exact_doi():
    items = [RawItem(title="A", doi="10.1000/xyz123"),
             RawItem(title="A again", doi="https://doi.org/10.1000/xyz123"),
             RawItem(title="B", doi="10.1000/other")]
    new, dup = batch_dedup(items)
    assert len(new) == 2 and len(dup) == 1


def test_batch_dedup_seen_dois():
    items = [RawItem(title="A", doi="10.1000/seen")]
    new, dup = batch_dedup(items, seen_dois={"10.1000/seen"})
    assert new == [] and len(dup) == 1


def test_exact_pmid_match_is_duplicate():
    cand = {"title": "Totally different", "authors": [], "doi": None, "pmid": "12345",
            "arxiv_id": None, "published_date": None}
    assert is_duplicate(cand, dict(cand, title="Other title"))[0] is True


def test_link_versions_keeps_both():
    link = link_versions({"arxiv_id": "2601.00001"}, {"doi": "10.1000/pub"})
    assert link["relation"] == "preprint_of"
