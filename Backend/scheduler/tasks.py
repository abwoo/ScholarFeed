"""Celery tasks: scheduled fetching + daily 08:30 Asia/Shanghai digest.

Polling is subscription-driven: the scheduled tasks only ever poll what
the user themselves subscribed to. There is no built-in journal list
and no built-in example query set — a fresh install with no
subscriptions polls nothing and writes nothing (blank delivery,
2026-11-30). The Tier-1 / Tier-2 names survive only as cadence labels
(hourly / on-demand); the sources always come from the user's own
SubscriptionSource rows.
"""
from __future__ import annotations

import datetime as dt

from scheduler.celery_app import celery_app

# Session factory for DB-backed tasks. Production default is api.deps.SessionLocal
# (imported lazily so importing this module never opens a DB connection);
# tests override it with an in-memory SQLite sessionmaker.
_session_factory = None


def _contact_email() -> str:
    """Polite-pool contact for Crossref/OpenAlex enrichment.

    SCHOLARFEED_CONTACT_EMAIL wins when set; CROSSREF_MAILTO
    (settings.crossref_mailto) is the legacy fallback. Empty when
    neither is set — enrichment then runs anonymously, never with an
    invented address.
    """
    from api.config import settings
    return settings.scholarfeed_contact_email or settings.crossref_mailto


def _get_session():
    global _session_factory
    if _session_factory is not None:
        return _session_factory()
    from api.deps import SessionLocal
    return SessionLocal()


FEED_HEALTH_KEEP_PER_SOURCE = 30


def _persist_feed_health(source_id: str, status: str, http_status: int | None,
                         items: int, latest_date, detail: str) -> int | None:
    """Append one FeedHealth row; returns its id, or None if the DB is unavailable
    (the check result itself is still returned to the caller). Only the
    newest 30 rows per source are kept: older rows are deleted on
    write, so the table cannot grow without bound."""
    from models import FeedHealth
    db = _get_session()
    try:
        row = FeedHealth(source_id=source_id, status=status, http_status=http_status,
                         items=items, latest_date=latest_date, detail=detail)
        db.add(row)
        db.commit()
        db.refresh(row)
        keep_ids = [r[0] for r in (db.query(FeedHealth.id)
                                   .filter(FeedHealth.source_id == source_id)
                                   .order_by(FeedHealth.id.desc())
                                   .limit(FEED_HEALTH_KEEP_PER_SOURCE).all())]
        if keep_ids:
            (db.query(FeedHealth)
             .filter(FeedHealth.source_id == source_id,
                     ~FeedHealth.id.in_(keep_ids))
             .delete(synchronize_session=False))
            db.commit()
        return row.id
    except Exception:
        db.rollback()
        return None
    finally:
        db.close()


@celery_app.task(name="scheduler.tasks.poll_tier1")
def poll_tier1(user_id: int = 1) -> dict:
    """Hourly poll (Tier-1 cadence) of the user's OWN subscriptions only.

    Specs are built from this user's enabled SubscriptionSource rows —
    never from a built-in journal list. A fresh install with no
    subscriptions polls nothing and writes nothing. Polling still
    persists: fetched items are written to the library
    (ingestion/writer.py) when the DB is reachable; a DB failure leaves
    the poll report intact and only drops persistence.
    """
    from ingestion.scheduler import poll_sources
    from models import Subscription, SubscriptionSource
    # Crossref budget is 6-8 queries/run: when the user has more sources
    # than that, the shared RateLimiter + PubMed/Europe PMC fallback in
    # poll_sources absorbs the overflow instead of hard retrying.
    db = None
    try:
        db = _get_session()
    except Exception:  # noqa: BLE001 - DB unavailable: poll read-only
        db = None
    try:
        specs: list[dict] = []
        if db is not None:
            rows = (db.query(SubscriptionSource)
                    .join(Subscription,
                          SubscriptionSource.subscription_id == Subscription.id)
                    .filter(Subscription.user_id == user_id,
                            Subscription.enabled == True)  # noqa: E712
                    .order_by(SubscriptionSource.id).all())
            specs = [{"source_type": r.source_type.value, "source_id": r.source_id}
                     for r in rows]
        report = poll_sources(specs, db=db, mailto=_contact_email())
        # Record the check time on every subscription that was polled, so
        # Subscription.last_checked_at (GET /subscriptions/) is real.
        if db is not None and specs:
            sub_ids = {r.subscription_id for r in
                       db.query(SubscriptionSource.subscription_id)
                       .join(Subscription,
                             SubscriptionSource.subscription_id == Subscription.id)
                       .filter(Subscription.user_id == user_id,
                               Subscription.enabled == True).all()}  # noqa: E712
            now = dt.datetime.now(dt.timezone.utc)
            (db.query(Subscription)
             .filter(Subscription.id.in_(sub_ids))
             .update({"last_checked_at": now}, synchronize_session=False))
            db.commit()
        return report
    finally:
        if db is not None:
            db.close()


@celery_app.task(name="scheduler.tasks.poll_tier2")
def poll_tier2(queries: list[dict] | None = None) -> dict:
    """On-demand poll of explicitly passed queries only.

    No default query set: called with no queries it polls nothing and
    writes nothing. (Previously the default was a built-in EEG/BCI
    validation query set; the validation vertical is a test set, not a
    product default, so it must be passed explicitly when needed.)
    """
    from ingestion.scheduler import poll_sources
    db = None
    try:
        db = _get_session()
    except Exception:  # noqa: BLE001 - DB unavailable: poll read-only
        db = None
    try:
        return poll_sources(queries or [], db=db, mailto=_contact_email())
    finally:
        if db is not None:
            db.close()


@celery_app.task(name="scheduler.tasks.generate_daily_digest")
def generate_daily_digest(user_id: int = 1) -> dict:
    """08:30 Asia/Shanghai. Fetches the last 24 h (72 h on Mondays) of papers
    from the DB, scores them with the existing relevance scorer, builds the
    digest with the existing build_digest, and persists one Digest row
    (same user+date is updated, not duplicated)."""
    from intelligence.digest import build_digest
    from intelligence.relevance import score_paper
    from models import Digest, Paper, ResearchInterest

    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    window_days = 3 if today.weekday() == 0 else 1  # Monday covers the weekend
    cutoff = (dt.datetime.combine(today, dt.time.min, tzinfo=dt.timezone.utc)
              - dt.timedelta(days=window_days))
    db = _get_session()
    try:
        try:
            from ingestion.fulltext import prune_expired_full_text_cache
            prune_expired_full_text_cache(db)
        except Exception:
            pass
        interests = db.query(ResearchInterest).filter(
            ResearchInterest.user_id == user_id).all()
        keywords = [{"keyword": ri.keyword, "cluster": ri.cluster,
                     "weight": ri.weight} for ri in interests]
        from sqlalchemy import and_ as _and, or_ as _or
        from sqlalchemy.orm import selectinload as _selectinload
        # The window cutoff is pushed into SQL (effective date =
        # published_date, else created_at; a paper with neither date
        # is kept) before limit(50): no full-table scan, no
        # Python-side date filter.
        papers = (db.query(Paper)
                  .options(_selectinload(Paper.journal))
                  .filter(_or(
                      Paper.published_date >= cutoff,
                      _and(Paper.published_date.is_(None),
                           Paper.created_at >= cutoff),
                      _and(Paper.published_date.is_(None),
                           Paper.created_at.is_(None))))
                  .order_by(Paper.published_date.desc().nullslast(),
                            Paper.created_at.desc())
                  .limit(50).all())
        recent = list(papers)
        # Window empty: `recent` stays empty and build_digest emits an
        # explicitly empty digest ("今日暂无新论文"). Older papers are
        # NOT pulled in to fill it — a digest dated today listing
        # days-old papers as today's would be a fabrication.
        scored: list[dict] = []
        for p in recent:
            score, matched = score_paper(p.title, p.abstract, keywords)
            journal_tier = p.journal.tier if p.journal is not None else None
            scored.append({"id": p.id, "title": p.title, "abstract": p.abstract,
                           "journal_name": p.journal_name, "journal_tier": journal_tier,
                           "published_date": p.published_date, "doi": p.doi,
                           "keywords": matched or (p.keywords or []),
                           "relevance_score": score})
        # Theme strength first, then recency (build_digest re-sorts by
        # relevance_score desc; pre-sort by recency so ties stay newest-first).
        def _sort_key(d: dict):
            v = d["published_date"]
            if v is None:
                return dt.datetime.min.replace(tzinfo=dt.timezone.utc)
            return v if v.tzinfo is not None else v.replace(tzinfo=dt.timezone.utc)

        scored.sort(key=_sort_key, reverse=True)
        digest = build_digest(scored, today)
        # Persist (upsert same user+calendar date).
        stamp = dt.datetime.combine(today, dt.time.min, tzinfo=dt.timezone.utc)
        existing = (db.query(Digest)
                    .filter(Digest.user_id == user_id,
                            Digest.date >= stamp,
                            Digest.date < stamp + dt.timedelta(days=1))
                    .first())
        if existing is not None:
            existing.title = digest["title"]
            existing.body_markdown = digest["body_markdown"]
            existing.paper_ids = digest["paper_ids"]
            existing.top_n = digest["top_n"]
            row = existing
        else:
            row = Digest(user_id=user_id, date=stamp, title=digest["title"],
                         body_markdown=digest["body_markdown"],
                         paper_ids=digest["paper_ids"], top_n=digest["top_n"])
            db.add(row)
        db.commit()
        db.refresh(row)
        persisted = True
    except Exception:
        db.rollback()
        persisted = False
        row = None
        digest = build_digest([], today)
    finally:
        db.close()
    return {"user_id": user_id, "date": today.isoformat(), "window_days": window_days,
            "paper_count": len(digest.get("paper_ids") or []),
            "digest_id": row.id if row is not None else None,
            "persisted": persisted, "digest": digest}


@celery_app.task(name="scheduler.tasks.check_feed_health")
def check_feed_health(url: str) -> dict:
    # check_feed itself retries transient network errors and returns
    # "not_applicable" for JSON API endpoints instead of a false failure.
    from adapters.rss.health import check_feed
    r = check_feed(url)
    persisted = _persist_feed_health(r.source_id, r.status, r.http_status,
                                     r.items, r.latest_date, r.detail) is not None
    return {"source_id": r.source_id, "ok": r.ok, "status": r.status,
            "http_status": r.http_status, "items": r.items, "detail": r.detail,
            "persisted": persisted}


@celery_app.task(name="scheduler.tasks.check_source_health")
def check_source_health_task(source_type: str, source_id: str) -> dict:
    """Health check routed by source kind: RSS/Atom via check_feed, API
    sources via their adapter's health_check (see adapters/rss/health.py).
    The result is persisted to FeedHealth so GET /health/feeds can serve it."""
    from adapters.rss.health import check_source_health
    r = check_source_health(source_type, source_id)
    persisted = _persist_feed_health(r.source_id, r.status, r.http_status,
                                     r.items, r.latest_date, r.detail) is not None
    return {"source_id": r.source_id, "ok": r.ok, "status": r.status,
            "http_status": r.http_status, "items": r.items, "detail": r.detail,
            "persisted": persisted}


@celery_app.task(name="scheduler.tasks.check_all_feed_health")
def check_all_feed_health(user_id: int = 1) -> dict:
    """Check every enabled SubscriptionSource the user owns, one
    check_source_health call per source (RSS/Atom via check_feed, API
    sources via their adapter's health_check). Each result is persisted
    to FeedHealth, so GET /health/feeds serves it. Runs on the beat
    schedule (every 6 h, see scheduler/celery_app.py) and on demand via
    POST /health/feeds/check. A fresh install with no subscriptions
    checks nothing and reports ``checked: 0``. One bad source never
    fails the run: its error is recorded in its result entry.
    """
    from models import Subscription, SubscriptionSource
    db = None
    try:
        db = _get_session()
    except Exception:  # noqa: BLE001 - DB unavailable: nothing to check
        return {"user_id": user_id, "checked": 0, "results": [],
                "error": "database unavailable"}
    try:
        rows = (db.query(SubscriptionSource)
                .join(Subscription,
                      SubscriptionSource.subscription_id == Subscription.id)
                .filter(Subscription.user_id == user_id,
                        Subscription.enabled == True)  # noqa: E712
                .order_by(SubscriptionSource.id).all())
        specs = [(r.source_type.value, r.source_id) for r in rows]
    finally:
        db.close()
    results = []
    for source_type, source_id in specs:
        try:
            results.append(check_source_health_task.run(source_type, source_id))
        except Exception as e:  # noqa: BLE001 - one bad source must not kill the run
            results.append({"source_id": source_id, "ok": False,
                            "status": "error", "http_status": None,
                            "items": 0, "detail": str(e), "persisted": False})
    return {"user_id": user_id, "checked": len(results), "results": results}
