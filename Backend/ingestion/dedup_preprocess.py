"""Pre-ingestion dedup: normalise identifiers, drop exact duplicates within one batch,
and flag items already seen (by DOI) before they reach the DB."""
from __future__ import annotations

import re

from adapters.base import RawItem

DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)


def clean_doi(raw: str | None) -> str | None:
    if not raw:
        return None
    m = DOI_RE.search(raw.strip())
    return m.group(0).lower() if m else None


def clean_arxiv_id(raw: str | None) -> str | None:
    if not raw:
        return None
    raw = raw.strip().lower().replace("arxiv:", "")
    m = re.search(r"(\d{4}\.\d{4,5})(v\d+)?", raw)
    return m.group(1) if m else None


def batch_dedup(items: list[RawItem], seen_dois: set[str] | None = None) -> tuple[list[RawItem], list[RawItem]]:
    """Returns (new_items, duplicates). Exact DOI / arXiv / URL match within the batch or seen set."""
    seen_dois = set(seen_dois or set())
    seen_keys: set[str] = set()
    new, dup = [], []
    for it in items:
        doi = clean_doi(it.doi)
        if doi:
            it.doi = doi
        arxiv = clean_arxiv_id(it.arxiv_id)
        if arxiv:
            it.arxiv_id = arxiv
        key = doi or arxiv or (it.url or "").strip().lower() or it.title.strip().lower()
        if key in seen_keys or (doi and doi in seen_dois):
            dup.append(it)
        else:
            seen_keys.add(key)
            new.append(it)
    return new, dup
