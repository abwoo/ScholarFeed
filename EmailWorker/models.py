"""Shared data model for the Mail-to-Feed Engine.

PaperDraft is the single unified output of every parser in parsers/.
Backend consumes it as JSON (see EmailWorker/README.md for the contract).

Dedup rule (from literature-subscriptions/monitor-plan.md): DOI is the
primary dedup key. When a DOI is absent, fall back to a normalized
(title + first author) key. Never invent a DOI to fill the field.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict


# source_type values emitted by the parsers. Keep in sync with router.py.
SOURCE_TYPES = (
    "scholar_alert",
    "pubmed_alert",
    "scopus_alert",
    "wos_alert",
    "cnki_alert",
    "springer_nature_toc",
    "elsevier_toc",
    "wiley_toc",
    "ieee_alert",
    "generic",
    "manual_import",
)


@dataclass
class PaperDraft:
    """One paper extracted from one email (one email -> N drafts)."""

    title: str = ""
    authors: str = ""            # free text, e.g. "A Smith, B Li, C Chen"
    journal: str = ""
    published_date: str = ""     # ISO YYYY-MM-DD when known, else "" (never guess)
    doi: str = ""                # "" when unknown; sample data uses EXAMPLE-DOI-*
    pmid: str = ""
    arxiv_id: str = ""
    abstract_snippet: str = ""   # short excerpt from the email, not a rewrite
    source_url: str = ""         # canonical article / DOI / PubMed / arXiv link
    source_type: str = "generic"  # one of SOURCE_TYPES
    raw_ref: str = ""            # verbatim source fragment this draft came from

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "PaperDraft":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in data.items() if k in known})

    def dedup_key(self) -> str:
        """DOI first; fall back to normalized title + first author."""
        doi = (self.doi or "").strip().lower()
        if doi and not doi.startswith("example-doi"):
            return f"doi:{doi}"
        title = re.sub(r"\W+", " ", (self.title or "").lower()).strip()
        first_author = (self.authors or "").split(",")[0].strip().lower()
        return f"title:{title}|author:{first_author}"

    def is_sample(self) -> bool:
        """True when this draft came from clearly-labelled sample data."""
        return (self.doi or "").upper().startswith("EXAMPLE-DOI")


def dedupe_drafts(drafts: list[PaperDraft]) -> list[PaperDraft]:
    """Drop exact duplicates by dedup_key, keeping first occurrence."""
    seen: set[str] = set()
    out: list[PaperDraft] = []
    for d in drafts:
        key = d.dedup_key()
        if key in seen:
            continue
        seen.add(key)
        out.append(d)
    return out
