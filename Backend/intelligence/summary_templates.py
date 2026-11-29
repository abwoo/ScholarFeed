"""AI summary templates. Every summary MUST state its evidence basis.

Two basis levels, never mixed:
  - 'abstract': only the abstract (+ title/metadata) was available.
  - 'full_text': full text was retrieved (open-access source only).
Summaries keep verbatim anchors (quote + source section) so claims stay checkable.
Paywalled full text is never fetched by circumvention; basis stays 'abstract' and
unverified method details are labelled 未核实.
"""
from __future__ import annotations

TEMPLATE_ABSTRACT = """【摘要依据 · 未读全文】
标题：{title}
期刊：{journal} · {date}
依据：标题 + 摘要 + 元数据（DOI: {doi}）
摘要原文要点：
{abstract_excerpt}
按摘要可确认的部分：{confirmed}
方法细节未核实：{unverified}
"""

TEMPLATE_FULL_TEXT = """【全文依据 · 已读开放获取全文】
标题：{title}
期刊：{journal} · {date}
依据：全文（来源：{full_text_source}，开放获取）+ DOI: {doi}
原文依据：
{evidence}
方法深讲：{methods}
开源资源：{open_resources}
"""


def render_summary(paper: dict, basis: str, **fields) -> str:
    if basis not in ("abstract", "full_text"):
        raise ValueError("basis must be 'abstract' or 'full_text'")
    tmpl = TEMPLATE_ABSTRACT if basis == "abstract" else TEMPLATE_FULL_TEXT
    ctx = {"title": paper.get("title", ""), "journal": paper.get("journal_name", ""),
           "date": paper.get("published_date", ""), "doi": paper.get("doi", "无"),
           "abstract_excerpt": (paper.get("abstract") or "")[:800],
           "confirmed": fields.get("confirmed", "见摘要原文要点"),
           "unverified": fields.get("unverified", "方法细节需看全文"),
           "full_text_source": fields.get("full_text_source", ""),
           "evidence": fields.get("evidence", ""),
           "methods": fields.get("methods", ""),
           "open_resources": fields.get("open_resources", "未提供")}
    return tmpl.format(**ctx)
