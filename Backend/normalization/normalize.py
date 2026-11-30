"""RawItem -> Paper (dict form; models.Paper rows are built by the ingestion writer).

Journal name: Crossref `container-title` wins over the feed's label.
Dates are normalised to UTC datetimes; missing identifiers stay None (never invented).
"""
from __future__ import annotations

import datetime as dt
import html
import re

from adapters.base import RawItem
from ingestion.dedup_preprocess import clean_arxiv_id, clean_doi

WS = re.compile(r"\s+")
# Feed titles that carry an author suffix, e.g. NBER RSS titles of the form
# "Some Working Paper Title -- by Jane Doe". The suffix is feed metadata,
# not part of the title, and is stripped (only when it follows " -- " /
# an em/en dash and starts with "by " plus at least two words — a single
# word after "by" may be part of the title itself, e.g. "-- by Design").
_AUTHOR_SUFFIX_RE = re.compile(r"\s+(?:--|—|–)\s+by\s+\S+(?:\s+\S+)+$", re.IGNORECASE)


def clean_title(title: str) -> str:
    # 标题常带 HTML 实体（如 &amp; &quot;）：先解实体再压空白，
    # 否则界面会原样显示 "&amp;"。
    title = html.unescape(title or "")
    title = WS.sub(" ", title.strip())
    return _AUTHOR_SUFFIX_RE.sub("", title).strip()


def clean_abstract(abstract: str | None) -> str | None:
    """摘要同样解实体并压空白；空摘要返回 None，不编内容。"""
    text = html.unescape(abstract or "").strip()
    return WS.sub(" ", text) or None


def clean_authors(authors: list[str]) -> list[str]:
    out = []
    for a in authors or []:
        a = WS.sub(" ", html.unescape(a).strip())
        if a and a.lower() not in ("et al", "et al."):
            out.append(a)
    return out


def clean_journal(journal: str | None) -> str | None:
    """期刊名同样解实体；空值保持 None。"""
    if journal is None:
        return None
    text = WS.sub(" ", html.unescape(journal).strip())
    return text or None


def normalize(item: RawItem, journal_override: str | None = None) -> dict:
    """Returns a Paper-shaped dict ready for the DB writer."""
    return {
        "title": clean_title(item.title),
        "abstract": clean_abstract(item.abstract),
        "authors": clean_authors(item.authors),
        "journal_name": clean_journal(journal_override or item.journal),
        "published_date": item.published,
        "doi": clean_doi(item.doi),
        "pmid": (item.pmid or "").strip() or None,
        "arxiv_id": clean_arxiv_id(item.arxiv_id),
        "url": item.url,
        "identifiers": dict(item.identifiers or {}),
        # Discovery provenance: set by poll_sources per spec
        # (RawItem.extra["source_id"]) so the writer can stamp
        # Paper.source_id. Absent for ad-hoc / direct ingests.
        "source_id": (item.extra or {}).get("source_id") or None,
        "keywords": [],
        "status": "preprint" if clean_arxiv_id(item.arxiv_id) and not clean_doi(item.doi)
                  else "published" if clean_doi(item.doi) else "unknown",
    }
