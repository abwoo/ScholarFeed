"""Daily digest generation: up to 12 papers by relevance, top 3 get full deep-dives.

The cap is an internal constant, not a user setting and not a config
value: there is no minimum (a library with 2 papers yields a 2-paper
digest, never padding) and no per-user size option. An empty library
yields an explicitly empty digest, never invented papers.

Deep-dive contract: research question + logic chain, methods deep-dive,
open resources (only what the paper actually provides — else '未提供', never invent a
link), borrowable points + limitations. Honest line when no Tier-1 blockbuster exists.
"""
from __future__ import annotations

import datetime as dt

from intelligence.relevance import rank_papers

TOP_N_FULL = 3
# Internal cap only (was DIGEST_SIZE = (8, 12); the "min 8" was never
# enforced anywhere — build_digest just took the top 12 — so the tuple
# is replaced by the single real bound. No user/config surface sets it.
DIGEST_MAX_PAPERS = 12


def build_digest(papers: list[dict], date: dt.date, user_timezone: str = "Asia/Shanghai",
                 now: dt.datetime | None = None) -> dict:
    """papers: normalised Paper dicts already sorted by relevance desc. Returns Digest fields.

    Ranking is relevance first, then effective date (see
    intelligence.relevance.rank_papers): a paper with no published_date
    is ranked by its ingest/fetch time, not demoted for missing a date.
    `now` is the reference time for undated papers; defaults to the clock.
    """
    ranked = rank_papers(papers, now=now)
    selected = ranked[:DIGEST_MAX_PAPERS]
    top = selected[:TOP_N_FULL]
    lines = [f"# ScholarFeed 日报 — {date.isoformat()}（{user_timezone} 08:30）", ""]
    if not selected:
        # Empty library / empty window: say so explicitly. Never imply
        # papers follow, and never invent any.
        lines.append("今日暂无新论文。")
        lines.append("")
    else:
        if not any(p.get("journal_tier") == 1 for p in selected):
            lines.append("今日无 Tier 1 重磅论文，以下为按相关度排序的最新论文。")
            lines.append("")
    for i, p in enumerate(selected, 1):
        deep = i <= TOP_N_FULL
        lines.append(f"## {i}. {p.get('title')}")
        lines.append(f"{p.get('journal_name') or '未知期刊'} · {p.get('published_date') or ''} · "
                     f"DOI: {p.get('doi') or '无'}")
        lines.append(f"命中：{', '.join(p.get('keywords') or []) or '期刊订阅'}")
        if deep:
            lines.append("")
            lines.append("**研究问题与逻辑链**：（按摘要/全文可确认的部分写；方法细节需看全文时如实标注）")
            lines.append("")
            lines.append("**方法深讲**：")
            lines.append("")
            lines.append("**开源资源**：未提供（论文未列出公开数据集/代码/问卷/预注册时如实写此句，不编链接）")
            lines.append("")
            lines.append("**可借鉴点与局限**：")
        else:
            lines.append("精简版深讲：逻辑链 + 方法要点 + 开源资源有无（见上）。")
        lines.append("")
    return {"title": f"ScholarFeed 日报 {date.isoformat()}",
            "body_markdown": "\n".join(lines),
            "paper_ids": [p.get("id") for p in selected if p.get("id")],
            "top_n": TOP_N_FULL}
