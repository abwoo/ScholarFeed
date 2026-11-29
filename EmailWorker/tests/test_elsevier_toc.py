"""Elsevier TOC parser test -- must NOT be routed to Scopus
(elsevier.com is a shared domain; see router.py)."""
from EmailWorker.parsers import elsevier_toc
from EmailWorker.router import route
from conftest import load_sample


def test_elsevier_toc_two_entries():
    email = load_sample("elsevier_toc_2.eml")
    assert route(email) == "elsevier_toc", "Elsevier TOC must not route to scopus"
    assert elsevier_toc.can_handle(email)
    drafts = elsevier_toc.parse(email)
    assert len(drafts) == 2
    assert drafts[0].title == "示例论文：EEG 源定位的新方法比较"
    assert drafts[0].journal == "示例神经影像杂志"
    assert drafts[1].doi == "EXAMPLE-DOI-ELSEVIER-02"
    assert all(d.source_type == "elsevier_toc" for d in drafts)
