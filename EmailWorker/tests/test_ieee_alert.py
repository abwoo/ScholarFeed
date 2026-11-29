"""IEEE alert parser test."""
from EmailWorker.parsers import ieee_alert
from conftest import load_sample


def test_ieee_two_entries():
    email = load_sample("ieee_alert_2.eml")
    assert ieee_alert.can_handle(email)
    drafts = ieee_alert.parse(email)
    assert len(drafts) == 2
    assert drafts[0].title == "示例论文：可穿戴 EEG 的低功耗放大器设计"
    assert drafts[0].journal == "IEEE 示例生物医学工程汇刊"
    assert drafts[0].published_date == "2026-11-20"
    assert "ieeexplore.ieee.org/document/99990001" in drafts[0].source_url
    assert all(d.source_type == "ieee_alert" for d in drafts)
