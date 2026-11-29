"""Scopus parser test (alert mail only; API status unverified)."""
from EmailWorker.parsers import scopus
from conftest import load_sample


def test_scopus_two_entries():
    email = load_sample("scopus_alert_2.eml")
    assert scopus.can_handle(email)
    drafts = scopus.parse(email)
    assert len(drafts) == 2
    assert drafts[0].doi == "EXAMPLE-DOI-SCOPUS-01"
    assert drafts[1].doi == "EXAMPLE-DOI-SCOPUS-02"
    assert drafts[0].journal == "示例神经工程"
    assert all(d.source_type == "scopus_alert" for d in drafts)


def test_scopus_api_status_is_unverified():
    assert "unverified" in scopus.SCOPUS_API_STATUS
