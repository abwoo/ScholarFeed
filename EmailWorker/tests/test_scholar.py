"""Scholar parser: one 10-paper alert email must split into 10 drafts."""
from EmailWorker.parsers import scholar
from EmailWorker.worker import handle_inbound_email
from conftest import load_sample, SAMPLES


def test_scholar_10_in_1_split():
    email = load_sample("scholar_alert_10.eml")
    assert scholar.can_handle(email)
    drafts = scholar.parse(email)
    assert len(drafts) == 10, f"expected 10 drafts, got {len(drafts)}"
    titles = [d.title for d in drafts]
    assert len(set(titles)) == 10, "all 10 drafts must have distinct titles"
    assert titles[0] == "示例研究：基于深度学习的 EEG 运动想象解码方法"
    assert all(d.source_type == "scholar_alert" for d in drafts)
    assert all(d.title for d in drafts)
    assert all(d.authors for d in drafts)
    assert all(d.journal for d in drafts)
    # Scholar alerts carry no DOI: never invent one.
    assert all(d.doi == "" for d in drafts)


def test_scholar_end_to_end_via_worker():
    raw = (SAMPLES / "scholar_alert_10.eml").read_bytes()
    result = handle_inbound_email(raw)
    assert result["status"] == "ok"
    assert result["parser"] == "scholar"
    assert len(result["drafts"]) == 10
