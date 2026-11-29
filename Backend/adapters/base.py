"""Unified SourceAdapter protocol. Every source — RSS, PubMed, arXiv, email — speaks this."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class RawItem:
    """Un-normalised item from any source; normalisation happens in normalization/."""
    title: str
    url: str | None = None
    abstract: str | None = None
    authors: list[str] = field(default_factory=list)
    journal: str | None = None
    published: dt.datetime | None = None
    doi: str | None = None
    pmid: str | None = None
    arxiv_id: str | None = None
    identifiers: dict[str, str] = field(default_factory=dict)
    extra: dict = field(default_factory=dict)


@dataclass
class HealthResult:
    source_id: str
    ok: bool
    http_status: int | None = None
    # ok | stale | empty | error | rate_limited | not_xml | not_applicable
    # not_applicable: this checker does not apply to the source (e.g. check_feed
    # called on a JSON API endpoint) — use the source adapter's health_check.
    status: str = "unknown"
    items: int = 0
    latest_date: dt.datetime | None = None
    detail: str = ""


class SourceAdapter(Protocol):
    """source_id: stable id (feed URL, journal ISSN, query key). source_type: see models.SourceType."""
    source_id: str
    source_type: str

    def fetch(self, since: dt.datetime | None = None, limit: int = 50) -> list[RawItem]:
        ...

    def health_check(self) -> HealthResult:
        ...
