"""CNKI parser test.

Covers the best-effort mail parsing AND the honesty requirement: the
module header must state no public API/RSS and unverified subscription
interface availability.
"""
import pathlib

from EmailWorker.parsers import cnki
from conftest import load_sample

CNKI_PATH = pathlib.Path(__file__).resolve().parents[1] / "parsers" / "cnki.py"


def test_cnki_two_entries():
    email = load_sample("cnki_alert_2.eml")
    assert cnki.can_handle(email)
    drafts = cnki.parse(email)
    assert len(drafts) == 2
    assert drafts[0].title == "示例论文：脑机接口技术研究进展"
    assert drafts[0].authors == "示例作者甲"
    assert drafts[0].journal == "示例中国神经科学杂志"
    assert drafts[0].published_date == "2026-11-20"
    assert drafts[1].authors == "测试作者乙"
    assert drafts[1].published_date == "2026-11-19"
    assert all(d.source_type == "cnki_alert" for d in drafts)
    # CNKI mail carries no DOI: never invent one.
    assert all(d.doi == "" for d in drafts)


def test_cnki_limitation_header_present():
    header = CNKI_PATH.read_text(encoding="utf-8")
    assert "NO PUBLIC API" in header
    assert "UNVERIFIED" in header
    assert "unverified" in cnki.CNKI_API_STATUS
