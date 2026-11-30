"""Liveness/readiness + feed-health surface (see adapters/rss/health.py for checks)."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.deps import get_db
from models import FeedHealth

router = APIRouter()


def feed_health_to_dict(r: FeedHealth) -> dict:
    checked = r.checked_at.isoformat() if r.checked_at is not None else None
    latest = r.latest_date.isoformat() if r.latest_date is not None else None
    return {"id": r.id, "source_id": r.source_id, "status": r.status,
            "ok": r.status == "ok", "http_status": r.http_status,
            "items": r.items, "latest_date": latest,
            "detail": r.detail, "checked_at": checked}


@router.get("/health")
def health():
    return {"status": "ok", "service": "scholarfeed-api"}


@router.get("/health/feeds")
def feed_health(db: Session = Depends(get_db)):
    """Latest FeedHealth row per source, newest check first. Rows are written
    by the scheduler's check_feed_health / check_source_health tasks (see
    scheduler/tasks.py); empty only until the first check has run."""
    from sqlalchemy import func as _func
    # One aggregate query for the newest row id per source, then one
    # fetch of exactly those rows — the full table is never pulled
    # into Python for dedup.
    latest_ids = [r[0] for r in (db.query(_func.max(FeedHealth.id))
                                 .group_by(FeedHealth.source_id).all())]
    rows = (db.query(FeedHealth)
            .filter(FeedHealth.id.in_(latest_ids))
            .order_by(FeedHealth.checked_at.desc(),
                      FeedHealth.id.desc()).all()) if latest_ids else []
    return {"feeds": [feed_health_to_dict(r) for r in rows]}


@router.post("/health/feeds/check")
def trigger_feed_health_check(user_id: int = 1):
    """Manually trigger the same sweep the 6-hourly beat runs
    (scheduler.tasks.check_all_feed_health): check every enabled
    subscription source for this user and persist the results to
    FeedHealth. Runs synchronously in the request — each source fetch
    is a real network call, so a user with many feeds waits for the
    sweep to finish. Returns the per-source results; an empty
    subscription list returns checked 0, never an error."""
    import scheduler.tasks as tasks
    return tasks.check_all_feed_health.run(user_id=user_id)
