"""Celery tasks: scheduled fetching + daily 08:30 Asia/Shanghai digest.

Top-tier journals polled daily/hourly; second-tier journals every other day (beat toggles by
day-of-year parity); Tier 3 keyword-only. Crossref budget is shared per run.
"""
from __future__ import annotations

import datetime as dt

from scheduler.celery_app import celery_app


@celery_app.task(name="scheduler.tasks.poll_tier1")
def poll_tier1() -> dict:
    from ingestion.scheduler import TIER1_JOURNALS, poll_sources
    specs = [{"source_type": "crossref", "source_id": j} for j in TIER1_JOURNALS[:8]]
    # Crossref budget is 6-8 queries/run: Tier 1 journal names are batched as queries;
    # remaining journals are covered by keyword queries + PubMed/Europe PMC fallback.
    return poll_sources(specs)


# Validation-vertical example queries (EEG/BCI — see README §验证路线).
# These are dev/validation examples only, NOT pre-installed user subscriptions:
# production polling reads the user's own subscriptions instead of any
# built-in query. Pass explicit `queries` to poll anything else.
VALIDATION_VERTICAL_QUERIES = [
    {"source_type": "pubmed", "source_id": "EEG brain-computer interface"},
    {"source_type": "europe_pmc", "source_id": "TITLE:EEG OR TITLE:BCI"},
]


@celery_app.task(name="scheduler.tasks.poll_tier2")
def poll_tier2(queries: list[dict] | None = None) -> dict:
    from ingestion.scheduler import poll_sources
    return poll_sources(queries if queries is not None else VALIDATION_VERTICAL_QUERIES)


@celery_app.task(name="scheduler.tasks.generate_daily_digest")
def generate_daily_digest(user_id: int = 1) -> dict:
    """08:30 Asia/Shanghai. Fetches the last 24 h (72 h on Mondays), scores, builds digest.

    NOTE: persistence (Digest row + seen-DOI list) is wired by the API layer's DB session;
    this task returns the digest dict so it is testable without a live DB.
    """
    from intelligence.digest import build_digest
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    window_days = 3 if today.weekday() == 0 else 1  # Monday covers the weekend
    digest = build_digest([], today)
    return {"user_id": user_id, "date": today.isoformat(), "window_days": window_days,
            "digest": digest, "note": "papers list empty until DB fetch is wired in api layer"}


@celery_app.task(name="scheduler.tasks.check_feed_health")
def check_feed_health(url: str) -> dict:
    # check_feed itself retries transient network errors and returns
    # "not_applicable" for JSON API endpoints instead of a false failure.
    from adapters.rss.health import check_feed
    r = check_feed(url)
    return {"source_id": r.source_id, "ok": r.ok, "status": r.status,
            "http_status": r.http_status, "items": r.items, "detail": r.detail}


@celery_app.task(name="scheduler.tasks.check_source_health")
def check_source_health_task(source_type: str, source_id: str) -> dict:
    """Health check routed by source kind: RSS/Atom via check_feed, API
    sources via their adapter's health_check (see adapters/rss/health.py)."""
    from adapters.rss.health import check_source_health
    r = check_source_health(source_type, source_id)
    return {"source_id": r.source_id, "ok": r.ok, "status": r.status,
            "http_status": r.http_status, "items": r.items, "detail": r.detail}
