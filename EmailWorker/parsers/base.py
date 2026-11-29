"""Shared helpers for all parsers. Every parser module exposes:

    NAME: str            # router key, e.g. "scholar"
    SOURCE_TYPE: str     # PaperDraft.source_type value
    can_handle(email) -> bool
    parse(email) -> list[PaperDraft]

Parsers must never raise on malformed mail: on failure they return []
(or a generic-style draft) and let the worker record the error. Parsers
must never invent a DOI, PMID, date or author: unknown fields stay "".
"""
from __future__ import annotations

import re
from urllib.parse import urlparse, parse_qs, unquote

from ..mime import ParsedEmail
from ..models import PaperDraft

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>]+", re.IGNORECASE)
PMID_RE = re.compile(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)", re.IGNORECASE)
ARXIV_RE = re.compile(r"arxiv\.org/(?:abs|pdf)/([0-9]+\.[0-9]+(?:v\d+)?)", re.IGNORECASE)
DATE_RE = re.compile(r"\b(20\d{2})[-/](0[1-9]|1[0-2])[-/](0[1-9]|[12]\d|3[01])\b")


def clean(text: str | None) -> str:
    """Collapse whitespace; strip surrounding quotes/brackets."""
    if not text:
        return ""
    text = re.sub(r"\s+", " ", text).strip()
    return text.strip("\"'“”‘’[]()")


def find_doi(text: str) -> str:
    """First DOI-like string, trailing punctuation stripped; '' if none.
    EXAMPLE-DOI placeholders are returned as-is (they are sample markers)."""
    if not text:
        return ""
    m = re.search(r"EXAMPLE-DOI[-\w]*", text, re.IGNORECASE)
    if m:
        return m.group(0).upper()
    m = DOI_RE.search(text)
    if not m:
        return ""
    return m.group(0).rstrip(".,);]")


def find_pmid(text: str) -> str:
    m = PMID_RE.search(text or "")
    return m.group(1) if m else ""


def find_arxiv_id(text: str) -> str:
    m = ARXIV_RE.search(text or "")
    return m.group(1) if m else ""


def find_date(text: str) -> str:
    """First ISO date found; '' if none (never guess a date)."""
    m = DATE_RE.search(text or "")
    return m.group(0).replace("/", "-") if m else ""


def unwrap_url(url: str) -> str:
    """Unwrap common redirect wrappers (e.g. scholar_url?url=...).

    Only 'url'/'u' params are unwrapped: 'q' is a search query on
    Scholar links, not a redirect target (unwrapping it once truncated
    a Scholar URL to its query string).
    """
    if not url:
        return ""
    try:
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)
        for key in ("url", "u"):
            if key in qs and qs[key]:
                return unquote(qs[key][0])
    except Exception:
        pass
    return url


def split_authors_journal(meta: str) -> tuple[str, str, str]:
    """Best-effort split of a 'Authors - Journal, Year' style line.

    Returns (authors, journal, year). Anything unparseable stays in
    authors and the rest stays empty -- never fabricate a journal name.
    """
    meta = clean(meta)
    if not meta:
        return "", "", ""
    year = ""
    m = re.search(r"\b(19|20)\d{2}\b", meta)
    if m:
        year = m.group(0)
    # Common shape: "A Smith, B Li - Journal Name, 2026" or with " - "
    if " - " in meta:
        authors, rest = meta.split(" - ", 1)
        journal = re.sub(r",?\s*\b(19|20)\d{2}\b.*$", "", rest).strip().rstrip(",")
        return clean(authors), clean(journal), year
    # Fallback: "Journal Name, 2026, ..." alone -> treat whole as journal.
    if year and "," not in meta.split(year)[0][-30:]:
        return "", clean(re.sub(r",?\s*\b(19|20)\d{2}\b.*$", "", meta)), year
    return meta, "", year


def soup_or_none(html: str):
    """BeautifulSoup object or None when bs4/lxml is unavailable."""
    if not html:
        return None
    try:
        from bs4 import BeautifulSoup

        return BeautifulSoup(html, "lxml")
    except Exception:
        return None


def _strip_tags(text: str) -> str:
    """Strip HTML tags + unescape entities (stdlib only)."""
    import html as _html

    return clean(_html.unescape(re.sub(r"<[^>]+>", " ", text or "")))


def extract_html_blocks(html: str, block_class: str) -> list[dict]:
    """Stdlib-only fallback for ``.block_class`` article blocks.

    Used when BeautifulSoup is unavailable: parsers must not silently
    lose journal/date metadata just because bs4 is missing. Splits the
    HTML on ``<div class="block_class">`` markers and extracts the first
    link, ``.meta`` line and ``.abstract`` from each chunk with regex.
    Returns [{'title', 'url', 'meta', 'snippet'}]; empty list when the
    HTML carries no such blocks.
    """
    if not html or not block_class:
        return []
    parts = re.split(
        r'<div[^>]*class="[^"]*\b' + re.escape(block_class) + r'\b[^"]*"[^>]*>',
        html,
        flags=re.IGNORECASE,
    )
    blocks: list[dict] = []
    for chunk in parts[1:]:
        m = re.search(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', chunk, flags=re.IGNORECASE | re.DOTALL)
        if not m:
            continue
        title = _strip_tags(m.group(2))
        if len(title) < 5:
            continue
        meta_m = re.search(
            r'<div[^>]*class="[^"]*\bmeta\b[^"]*"[^>]*>(.*?)</div>',
            chunk, flags=re.IGNORECASE | re.DOTALL,
        )
        abs_m = re.search(
            r'<div[^>]*class="[^"]*\babstract\b[^"]*"[^>]*>(.*?)</div>',
            chunk, flags=re.IGNORECASE | re.DOTALL,
        )
        blocks.append({
            "title": title,
            "url": m.group(1),
            "meta": _strip_tags(meta_m.group(1)) if meta_m else "",
            "snippet": _strip_tags(abs_m.group(1)) if abs_m else "",
            "raw": _strip_tags(chunk),
        })
    return blocks


def drafts_from_html_blocks(html: str, block_class: str, source_type: str) -> list:
    """Build PaperDrafts from ``.block_class`` blocks without bs4."""
    drafts = []
    for b in extract_html_blocks(html, block_class):
        drafts.append(draft_from_block(
            title=b["title"], source_type=source_type, source_url=b["url"],
            meta=b["meta"], snippet=b["snippet"], raw_ref=b["raw"],
        ))
    return drafts


def draft_from_block(
    *,
    title: str,
    source_type: str,
    source_url: str = "",
    meta: str = "",
    snippet: str = "",
    raw_ref: str = "",
) -> PaperDraft:
    authors, journal, year = split_authors_journal(meta)
    doi = find_doi(f"{source_url} {raw_ref}")
    return PaperDraft(
        title=clean(title),
        authors=authors,
        journal=journal,
        published_date=find_date(meta),
        doi=doi,
        pmid=find_pmid(source_url),
        arxiv_id=find_arxiv_id(source_url),
        abstract_snippet=clean(snippet),
        source_url=unwrap_url(source_url),
        source_type=source_type,
        raw_ref=clean(raw_ref)[:2000],
    )
