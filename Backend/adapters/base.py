"""Unified SourceAdapter protocol. Every source — RSS, PubMed, arXiv, email — speaks this."""
from __future__ import annotations

import datetime as dt
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Protocol


# Compliant User-Agent identifying the project. No mailto is baked in here:
# the project has no public contact mailbox, so adapters only add a mailto
# when the deployer configures one (Crossref/OpenAlex `mailto` param).
USER_AGENT = "ScholarFeed/1.0 (https://github.com/abwoo/ScholarFeed)"

MAX_RETRIES_429 = 3

# A Retry-After above this means the upstream budget is exhausted until a
# reset far outside this run (e.g. OpenAlex midnight-UTC reset); retrying
# inside the run is futile, so fail fast with the reset time attached.
MAX_RETRY_AFTER_S = 60.0


class RateLimitedError(Exception):
    """Upstream API answered HTTP 429 after all backoff retries were exhausted.

    Callers must treat this as a degraded-source signal (skip the source,
    fall back, report `rate_limited` in health checks) — never a crash.
    `retry_after` carries the server's Retry-After value when one was sent.
    """

    def __init__(self, source: str, status: int = 429, retry_after: str | None = None,
                 detail: str = ""):
        self.source = source
        self.status = status
        self.retry_after = retry_after
        self.detail = detail or f"{source} rate-limited (HTTP 429) after retries exhausted"
        super().__init__(self.detail)


def backoff_delay(attempt: int, retry_after: str | None = None) -> float:
    """Exponential backoff: 2s, 4s, 8s; Retry-After header wins when present.

    Retry-After is capped at 60 s: OpenAlex answered 429 with
    `Retry-After: 62177` on 2026-11-30 (budget resets at midnight UTC) and
    honouring that verbatim would stall a run for ~17 h. A value above the
    cap means "don't retry in this run" — see fetch_json_with_backoff.
    """
    if retry_after:
        try:
            return min(max(float(retry_after), 1.0), MAX_RETRY_AFTER_S)
        except ValueError:
            pass
    return 2.0 * (2 ** attempt)


def fetch_json_with_backoff(url: str, headers: dict, source: str,
                            max_retries: int = MAX_RETRIES_429, timeout: int = 30) -> dict:
    """GET a JSON endpoint with exponential backoff on HTTP 429.

    Retries 429 up to `max_retries` times (2/4/8 s, Retry-After wins, capped
    at 60 s), then raises RateLimitedError. If the server's Retry-After
    exceeds the cap, the budget is exhausted until a distant reset, so the
    error is raised immediately instead of retrying. Other HTTP errors
    propagate as HTTPError.
    """
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as res:
                return json.loads(res.read())
        except urllib.error.HTTPError as e:
            last_exc = e
            if e.code == 429:
                retry_after = e.headers.get("Retry-After")
                try:
                    reset_in = float(retry_after) if retry_after else None
                except ValueError:
                    reset_in = None
                if reset_in is not None and reset_in > MAX_RETRY_AFTER_S:
                    raise RateLimitedError(source, status=429,
                                           retry_after=retry_after) from e
                if attempt < max_retries:
                    time.sleep(backoff_delay(attempt, retry_after))
                    continue
                raise RateLimitedError(source, status=429,
                                       retry_after=retry_after) from e
            raise
    raise last_exc  # type: ignore[misc]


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
