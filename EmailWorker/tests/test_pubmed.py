"""PubMed parser test."""
from EmailWorker.parsers import pubmed
from conftest import load_sample


def test_pubmed_two_entries():
    email = load_sample("pubmed_alert_2.eml")
    assert pubmed.can_handle(email)
    drafts = pubmed.parse(email)
    assert len(drafts) == 2
    assert drafts[0].pmid == "99999901"
    assert drafts[1].pmid == "99999902"
    assert drafts[0].title == "示例论文：EEG 信号的跨被试泛化研究"
    assert drafts[0].journal == "示例神经科学杂志"
    assert drafts[0].published_date == "2026-11-20"
    assert drafts[0].source_url == "https://pubmed.ncbi.nlm.nih.gov/99999901/"
    assert all(d.source_type == "pubmed_alert" for d in drafts)
