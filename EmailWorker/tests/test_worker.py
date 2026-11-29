"""Worker end-to-end tests: inbound bytes -> structured task JSON."""
from EmailWorker.models import PaperDraft, dedupe_drafts
from EmailWorker.worker import handle_inbound_email
from conftest import SAMPLES


def test_worker_scholar_10_drafts():
    result = handle_inbound_email((SAMPLES / "scholar_alert_10.eml").read_bytes())
    assert result["status"] == "ok"
    assert result["parser"] == "scholar"
    assert len(result["drafts"]) == 10
    keys = {"title", "authors", "journal", "published_date", "doi", "pmid",
            "arxiv_id", "abstract_snippet", "source_url", "source_type", "raw_ref"}
    assert all(set(d.keys()) == keys for d in result["drafts"])


def test_worker_empty_bytes_is_error_not_crash():
    result = handle_inbound_email(b"")
    assert result["status"] == "error"
    assert result["drafts"] == []


def test_worker_unknown_mail_falls_back_to_generic_not_empty():
    result = handle_inbound_email((SAMPLES / "generic_unknown_1.eml").read_bytes())
    assert result["status"] == "ok"
    assert result["parser"] == "generic"
    assert len(result["drafts"]) == 1


def test_dedupe_by_doi():
    a = PaperDraft(title="T", doi="10.1234/abc")
    b = PaperDraft(title="T copy", doi="10.1234/abc")
    c = PaperDraft(title="Other", doi="10.1234/def")
    assert len(dedupe_drafts([a, b, c])) == 2
