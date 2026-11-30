"""Obsidian adapter: export a finished note into the user's vault.

No network, no key, no server: it builds an ``obsidian://`` URL the iOS
client opens (``open`` for an existing note, ``new`` to create one).
The vault name is user config (stored via POST /plugins/obsidian/config
or the iOS settings UI), never a default — without a vault the adapter
raises PluginNotConnectedError with a Chinese reason instead of
building a URL that would open the wrong place.
"""
from __future__ import annotations

import urllib.parse

from plugins.errors import PluginError, PluginNotConnectedError

SCHEME = "obsidian://"


def _vault(vault: str | None) -> str:
    name = (vault or "").strip()
    if not name:
        raise PluginNotConnectedError(
            "未连接：未配置 Obsidian vault。请在插件设置里填写你的 vault "
            "名称（Obsidian 左下角 vault 名），再导出笔记。")
    return name


def _slug(title: str) -> str:
    clean = "".join(c if c.isalnum() or c in (" ", "-", "_") else ""
                    for c in (title or "").strip())
    return " ".join(clean.split()) or "ScholarFeed 笔记"


def sanitize_filename(title: str, year: int | str | None = None) -> str:
    """Default export filename: "论文标题-年份.md".

    Illegal filename characters (``/ \\ : * ? " < > |`` and control
    characters) are dropped, runs of whitespace collapse to one space,
    and trailing dots / spaces are stripped (Windows rejects them).
    An empty title becomes "未命名论文". The name is capped at 100
    characters (before ".md") so long titles stay a valid filename.
    Never invents a title or a year: without a year there is no suffix.
    """
    import re
    clean = re.sub(r"[/\\:*?\"<>|\x00-\x1f]", "", title or "")
    clean = re.sub(r"\s+", " ", clean).strip().strip(".")
    if not clean:
        clean = "未命名论文"
    if year:
        clean = f"{clean}-{year}"
    if len(clean) > 100:
        clean = clean[:100].rstrip().rstrip(".")
    return f"{clean}.md"


def _field_text(field) -> str:
    """One AI-interpretation field: a plain string, or a dict with
    ``text`` (+ optional ``quotes``). Missing / empty -> "未提供"."""
    if field is None:
        return "未提供"
    if isinstance(field, dict):
        text = str(field.get("text") or "").strip()
        return text if text else "未提供"
    text = str(field).strip()
    return text if text else "未提供"


def _field_quotes(field) -> list[str]:
    if isinstance(field, dict):
        return [str(q).strip() for q in (field.get("quotes") or [])
                if str(q).strip()]
    return []


def build_paper_markdown(title: str, *, authors=None, year=None,
                         doi: str | None = None, url: str | None = None,
                         abstract: str | None = None,
                         highlights: list[dict] | None = None,
                         note: str | None = None,
                         interpretation: dict | None = None) -> str:
    """One paper's highlights, article note and AI interpretation as a
    single Markdown document (the Obsidian export body).

    Sections: title, authors, year, DOI / original link, abstract,
    highlights (selected text + note each), article note, AI
    interpretation (the six fields: research question, logic chain,
    method deep dive, validation methods, limitations, reusable
    points — quotes as blockquotes). Any missing paragraph says
    "未提供" — nothing is invented, and no credential is ever written
    into the document: this function takes no key of any kind.
    """
    lines: list[str] = []
    clean_title = (title or "").strip() or "未命名论文"
    lines.append(f"# {clean_title}")
    lines.append("")
    author_text = ""
    if authors:
        if isinstance(authors, str):
            author_text = authors.strip()
        else:
            author_text = "、".join(str(a).strip() for a in authors
                                    if str(a).strip())
    lines.append(f"作者：{author_text if author_text else '未提供'}")
    lines.append(f"年份：{year if year else '未提供'}")
    doi_text = (doi or "").strip()
    lines.append(f"DOI：{doi_text if doi_text else '未提供'}")
    link = (url or "").strip()
    if not link and doi_text:
        link = f"https://doi.org/{doi_text}"
    lines.append(f"原文链接：{link if link else '未提供'}")
    lines.append("")
    lines.append("## 摘要")
    lines.append("")
    abstract_text = (abstract or "").strip()
    lines.append(abstract_text if abstract_text else "未提供")
    lines.append("")
    lines.append("## 高亮")
    lines.append("")
    if highlights:
        for h in highlights:
            text = str((h or {}).get("text") or "").strip()
            if not text:
                continue
            lines.append(f"- “{text}”")
            h_note = str((h or {}).get("note") or "").strip()
            if h_note:
                lines.append(f"  - 笔记：{h_note}")
    else:
        lines.append("未提供")
    lines.append("")
    lines.append("## 笔记")
    lines.append("")
    note_text = (note or "").strip()
    lines.append(note_text if note_text else "未提供")
    lines.append("")
    lines.append("## AI 解读")
    lines.append("")
    interp = interpretation or {}
    fields = [
        ("研究问题", interp.get("research_question")),
        ("逻辑链", interp.get("logic_chain")),
        ("方法深讲", interp.get("method_deep_dive")),
        ("验证方法", interp.get("validation_methods")),
        ("局限", interp.get("limitations")),
        ("可借鉴点", interp.get("reusable_points")),
    ]
    for label, field in fields:
        lines.append(f"### {label}")
        lines.append("")
        lines.append(_field_text(field))
        for quote in _field_quotes(field):
            lines.append(f"> “{quote}”")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def export_paper_note(title: str, vault: str | None, *,
                      authors=None, year=None, doi: str | None = None,
                      url: str | None = None, abstract: str | None = None,
                      highlights: list[dict] | None = None,
                      note: str | None = None,
                      interpretation: dict | None = None,
                      folder: str = "ScholarFeed") -> dict:
    """Build the paper Markdown and the obsidian://new URL for it.

    Returns {"url", "vault", "file", "markdown"} — the caller (iOS)
    opens the URL; the backend never writes into the user's vault.
    The filename is the sanitised "标题-年份.md" inside ``folder``.
    """
    name = _vault(vault)
    markdown = build_paper_markdown(
        title, authors=authors, year=year, doi=doi, url=url,
        abstract=abstract, highlights=highlights, note=note,
        interpretation=interpretation)
    filename = f"{folder}/{sanitize_filename(title, year)}"
    q = urllib.parse.urlencode({"vault": name, "file": filename,
                                "content": markdown})
    return {"url": f"{SCHEME}new?{q}", "vault": name, "file": filename,
            "markdown": markdown}


def open_note_url(file: str, vault: str | None) -> str:
    """obsidian://open?vault=...&file=... — open an existing note."""
    name = _vault(vault)
    q = urllib.parse.urlencode({"vault": name, "file": file})
    return f"{SCHEME}open?{q}"


def export_note(title: str, body: str, vault: str | None,
                folder: str = "ScholarFeed") -> dict:
    """Build the obsidian://new URL that creates the note.

    Returns {"url", "vault", "file"} — the caller (iOS) opens the URL;
    the backend never writes into the user's vault itself. ``body`` is
    the already-written interpretation text; nothing is generated here.
    """
    name = _vault(vault)
    if not (body or "").strip():
        raise PluginError("导出失败：笔记内容为空")
    filename = f"{folder}/{_slug(title)}.md"
    q = urllib.parse.urlencode({"vault": name, "file": filename,
                                "content": body})
    return {"url": f"{SCHEME}new?{q}", "vault": name, "file": filename}
