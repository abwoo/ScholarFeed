"""Obsidian paper-note export: Markdown generation + filename rules
(Group B, 2026-11-30).

Pure functions in ``plugins/obsidian.py`` — no network, no key, no
vault writes: the export only builds an ``obsidian://new`` URL the iOS
client opens. Tests cover the Markdown content (highlights + article
note + the six AI-interpretation fields), the "未提供" honesty rule,
the "标题-年份.md" filename sanitiser, and that no credential ever
appears in the exported content.
"""
import urllib.parse

import pytest

import plugins.obsidian as obsidian_module
from plugins.errors import PluginNotConnectedError

SENTINEL_KEY = "sentinel-key-that-must-never-appear-98765"

FULL_INTERPRETATION = {
    "research_question": {"text": "能否从头皮 EEG 解码意图？",
                          "quotes": ["we decode intent from scalp EEG"]},
    "logic_chain": "先降噪，再提取时频特征，最后分类。",
    "method_deep_dive": {"text": "流匹配去噪 + 线性解码。", "quotes": []},
    "validation_methods": "留一被试交叉验证。",
    "limitations": "样本量小，仅 12 人。",
    "reusable_points": "时频特征 pipeline 可复用。",
}


def test_markdown_contains_highlights_note_and_interpretation():
    md = obsidian_module.build_paper_markdown(
        "EEG decoding with deep nets",
        authors=["Ada Lovelace", "Bo Zhang"], year=2024,
        doi="10.1234/eeg.1",
        abstract="We decode EEG from scalp recordings.",
        highlights=[
            {"text": "解码准确率 82%", "note": "比基线高 9 个点"},
            {"text": "仅用 8 通道"},
        ],
        note="值得精读：方法可借鉴到自己的闭环实验台。",
        interpretation=FULL_INTERPRETATION)
    assert "# EEG decoding with deep nets" in md
    assert "Ada Lovelace、Bo Zhang" in md
    assert "2024" in md
    assert "10.1234/eeg.1" in md
    assert "https://doi.org/10.1234/eeg.1" in md
    assert "We decode EEG from scalp recordings." in md
    assert "解码准确率 82%" in md
    assert "比基线高 9 个点" in md
    assert "仅用 8 通道" in md
    assert "值得精读" in md
    for label in ("研究问题", "逻辑链", "方法深讲", "验证方法",
                  "局限", "可借鉴点"):
        assert label in md
    assert "能否从头皮 EEG 解码意图？" in md
    assert "we decode intent from scalp EEG" in md
    assert "流匹配去噪" in md
    assert "样本量小" in md
    assert "未提供" not in md


def test_markdown_missing_sections_say_not_provided_not_invented():
    md = obsidian_module.build_paper_markdown("Untitled paper")
    assert "# Untitled paper" in md
    assert "作者：未提供" in md
    assert "年份：未提供" in md
    assert "DOI：未提供" in md
    assert "原文链接：未提供" in md
    assert md.count("未提供") >= 7  # meta + abstract + highlights + note
    # No DOI, URL or year is ever fabricated.
    assert "doi.org" not in md
    assert "20" not in md.split("## 摘要")[0]


def test_markdown_never_contains_a_credential(monkeypatch):
    monkeypatch.setenv("ZOTERO_API_KEY", SENTINEL_KEY)
    monkeypatch.setenv("EXA_API_KEY", SENTINEL_KEY)
    md = obsidian_module.build_paper_markdown(
        "EEG decoding", authors=["Ada Lovelace"], year=2024,
        doi="10.1234/eeg.1", abstract="Abstract.",
        highlights=[{"text": "highlight", "note": "note"}],
        note="my note", interpretation=FULL_INTERPRETATION)
    assert SENTINEL_KEY not in md
    assert "API Key" not in md
    assert "api_key" not in md.lower()


def test_sanitize_filename_default_title_year():
    assert obsidian_module.sanitize_filename(
        "EEG decoding with deep nets", 2024) == \
        "EEG decoding with deep nets-2024.md"
    assert obsidian_module.sanitize_filename(
        "EEG decoding with deep nets") == \
        "EEG decoding with deep nets.md"


def test_sanitize_filename_strips_illegal_characters():
    assert obsidian_module.sanitize_filename(
        'A/B\\C:D*E?F"G<H>I|J', 2024) == "ABCDEFGHIJ-2024.md"
    # Trailing dots / spaces (rejected by Windows) are stripped.
    assert obsidian_module.sanitize_filename("Paper title... ", 2024) == \
        "Paper title-2024.md"
    # Runs of whitespace collapse; Chinese titles are kept.
    assert obsidian_module.sanitize_filename("脑机接口  综述", 2025) == \
        "脑机接口 综述-2025.md"


def test_sanitize_filename_empty_title_falls_back():
    assert obsidian_module.sanitize_filename("", 2024) == "未命名论文-2024.md"
    assert obsidian_module.sanitize_filename("   ") == "未命名论文.md"
    assert obsidian_module.sanitize_filename("///", None) == "未命名论文.md"


def test_sanitize_filename_caps_length():
    name = obsidian_module.sanitize_filename("a" * 200, 2024)
    assert name.endswith(".md")
    assert len(name) <= 104  # 100 chars + ".md"
    assert name.startswith("a" * 100)


def test_export_paper_note_builds_obsidian_url_with_markdown():
    result = obsidian_module.export_paper_note(
        "EEG decoding with deep nets", "MyVault",
        authors=["Ada Lovelace"], year=2024, doi="10.1234/eeg.1",
        abstract="We decode EEG.",
        highlights=[{"text": "解码准确率 82%", "note": "比基线高"}],
        note="值得精读。", interpretation=FULL_INTERPRETATION)
    assert result["vault"] == "MyVault"
    assert result["file"] == \
        "ScholarFeed/EEG decoding with deep nets-2024.md"
    assert result["url"].startswith("obsidian://new?")
    query = urllib.parse.parse_qs(
        urllib.parse.urlparse(result["url"]).query)
    assert query["vault"] == ["MyVault"]
    assert query["file"] == ["ScholarFeed/EEG decoding with deep nets-2024.md"]
    assert query["content"] == [result["markdown"]]
    assert "解码准确率 82%" in result["markdown"]
    assert "值得精读" in result["markdown"]
    assert "能否从头皮 EEG 解码意图？" in result["markdown"]


def test_export_paper_note_without_vault_fails_in_chinese():
    with pytest.raises(PluginNotConnectedError) as excinfo:
        obsidian_module.export_paper_note("EEG decoding", None)
    assert "vault" in str(excinfo.value)
    with pytest.raises(PluginNotConnectedError):
        obsidian_module.export_paper_note("EEG decoding", "   ")
