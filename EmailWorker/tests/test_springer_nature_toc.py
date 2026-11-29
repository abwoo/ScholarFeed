"""Springer Nature TOC parser test."""
from EmailWorker.parsers import springer_nature_toc
from conftest import load_sample


def test_springer_nature_toc_two_entries():
    email = load_sample("springer_nature_toc_2.eml")
    assert springer_nature_toc.can_handle(email)
    drafts = springer_nature_toc.parse(email)
    assert len(drafts) == 2
    assert drafts[0].doi == "EXAMPLE-DOI-SPRINGER-01"
    assert drafts[0].journal == "示例神经科学杂志"
    assert drafts[0].published_date == "2026-11-21"
    assert drafts[1].title == "示例论文：大脑基础模型的 scaling 研究"
    assert all(d.source_type == "springer_nature_toc" for d in drafts)
