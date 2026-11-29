"""Manual import + corrections tests."""
import json

from EmailWorker.corrections import (
    append_correction, load_corrections, new_correction,
)
from EmailWorker.manual_import import load_csv, load_json
from EmailWorker.models import PaperDraft


def test_manual_import_json(tmp_path):
    data = [{"title": "示例论文：手动导入测试", "authors": "示例作者",
             "journal": "示例杂志", "doi": "", "source_type": "cnki_alert"}]
    path = tmp_path / "papers.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    drafts = load_json(str(path))
    assert len(drafts) == 1
    assert drafts[0].title == "示例论文：手动导入测试"
    assert drafts[0].doi == ""


def test_manual_import_csv(tmp_path):
    path = tmp_path / "papers.csv"
    path.write_text("title,authors,journal,doi\n示例论文：CSV 导入,示例作者,示例杂志,\n",
                    encoding="utf-8")
    drafts = load_csv(str(path))
    assert len(drafts) == 1
    assert drafts[0].authors == "示例作者"


def test_correction_roundtrip(tmp_path):
    draft = PaperDraft(title="截断的标题", source_type="generic")
    rec = new_correction(draft, {"title": "完整标题"}, corrected_by="pamuk",
                         reason="parser truncated title")
    path = str(tmp_path / "corrections.jsonl")
    append_correction(path, rec)
    loaded = load_corrections(path)
    assert len(loaded) == 1
    fixed = loaded[0].apply(draft)
    assert fixed.title == "完整标题"
    assert loaded[0].status == "applied"
