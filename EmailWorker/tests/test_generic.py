"""Generic fallback parser test: nothing is ever silently dropped."""
from EmailWorker.parsers import generic
from conftest import load_sample


def test_generic_unknown_mail_kept_whole():
    email = load_sample("generic_unknown_1.eml")
    drafts = generic.parse(email)
    assert len(drafts) == 1
    assert drafts[0].source_type == "generic"
    # Raw content preserved for manual correction.
    assert "无法识别来源" in drafts[0].raw_ref
    assert drafts[0].abstract_snippet != ""


def test_generic_mail_with_dois_splits_per_doi():
    email = load_sample("generic_with_dois.eml")
    drafts = generic.parse(email)
    assert len(drafts) == 2
    dois = {d.doi for d in drafts}
    assert dois == {"EXAMPLE-DOI-GENERIC-01", "EXAMPLE-DOI-GENERIC-02"}
    assert all(d.source_type == "generic" for d in drafts)
