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
    rows = (db.query(FeedHealth)
            .order_by(FeedHealth.checked_at.desc(), FeedHealth.id.desc()).all())
    seen: set[str] = set()
    latest = []
    for r in rows:
        if r.source_id in seen:
            continue
        seen.add(r.source_id)
        latest.append(feed_health_to_dict(r))
    return {"feeds": latest}
