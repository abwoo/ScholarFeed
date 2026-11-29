"""Web of Science parser test (alert mail only; API status unverified)."""
from EmailWorker.parsers import wos
from conftest import load_sample


def test_wos_two_entries():
    email = load_sample("wos_alert_2.eml")
    assert wos.can_handle(email)
    drafts = wos.parse(email)
    assert len(drafts) == 2
    assert drafts[0].doi == "EXAMPLE-DOI-WOS-01"
    assert drafts[1].doi == "EXAMPLE-DOI-WOS-02"
    assert drafts[0].journal == "示例神经科学杂志"
    assert all(d.source_type == "wos_alert" for d in drafts)


def test_wos_api_status_is_unverified():
    assert "unverified" in wos.WOS_API_STATUS
