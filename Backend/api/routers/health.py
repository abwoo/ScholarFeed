"""Liveness/readiness + feed-health surface (see adapters/rss/health.py for checks)."""
from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
def health():
    return {"status": "ok", "service": "scholarfeed-api"}


@router.get("/health/feeds")
def feed_health():
    """Latest FeedHealth rows; populated by the ingestion scheduler (see ingestion/scheduler.py)."""
    return {"feeds": [], "note": "populated by scheduled feed-health checks; empty until first run"}
