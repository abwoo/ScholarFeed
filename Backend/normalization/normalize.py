"""RawItem -> Paper (dict form; models.Paper rows are built by the ingestion writer).

Journal name: Crossref `container-title` wins over the feed's label (monitor-plan.md).
Dates are normalised to UTC datetimes; missing identifiers stay None (never invented).
"""
from __future__ import annotations

import datetime as dt
import re

from adapters.base import RawItem
from ingestion.dedup_preprocess import clean_arxiv_id, clean_doi

WS = re.compile(r"\s+")


def clean_title(title: str) -> str:
    return WS.sub(" ", (title or "").strip())


def clean_authors(authors: list[str]) -> list[str]:
    out = []
    for a in authors or []:
        a = WS.sub(" ", a.strip())
        if a and a.lower() not in ("et al", "et al."):
            out.append(a)
    return out


def normalize(item: RawItem, journal_override: str | None = None) -> dict:
    """Returns a Paper-shaped dict ready for the DB writer."""
    return {
        "title": clean_title(item.title),
        "abstract": (item.abstract or "").strip() or None,
        "authors": clean_authors(item.authors),
        "journal_name": journal_override or item.journal,
        "published_date": item.published,
        "doi": clean_doi(item.doi),
        "pmid": (item.pmid or "").strip() or None,
        "arxiv_id": clean_arxiv_id(item.arxiv_id),
        "url": item.url,
        "identifiers": dict(item.identifiers or {}),
        "keywords": [],
        "status": "preprint" if clean_arxiv_id(item.arxiv_id) and not clean_doi(item.doi)
                  else "published" if clean_doi(item.doi) else "unknown",
    }
