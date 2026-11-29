"""Wiley TOC parser test -- must NOT be routed to Springer Nature
("Table of Contents" is a generic subject; see router.py)."""
from EmailWorker.parsers import wiley_toc
from EmailWorker.router import route
from conftest import load_sample


def test_wiley_toc_two_entries():
    email = load_sample("wiley_toc_2.eml")
    assert route(email) == "wiley_toc", "Wiley TOC must not route to springer_nature_toc"
    assert wiley_toc.can_handle(email)
    drafts = wiley_toc.parse(email)
    assert len(drafts) == 2
    assert drafts[0].doi == "EXAMPLE-DOI-WILEY-01"
    assert drafts[1].doi == "EXAMPLE-DOI-WILEY-02"
    assert drafts[0].journal == "示例神经科学杂志"
    assert all(d.source_type == "wiley_toc" for d in drafts)
