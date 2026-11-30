"""Celery app. Broker/result backend: Redis (see docker-compose.yml)."""
import logging
from zoneinfo import ZoneInfo

from celery import Celery
from celery.schedules import crontab

from api.config import settings

logger = logging.getLogger(__name__)


def _digest_schedule():
    """Daily-digest beat schedule from settings.digest_time ("HH:MM")
    and settings.digest_timezone. The schedule used to hardcode 08:30
    Asia/Shanghai while Settings carried digest_time / digest_timezone —
    changing the env vars silently did nothing. An unparseable time or
    unknown timezone falls back to 08:30 Asia/Shanghai with a warning,
    never a beat that refuses to start."""
    hour, minute = 8, 30
    try:
        hour_text, minute_text = settings.digest_time.strip().split(":")
        hour, minute = int(hour_text), int(minute_text)
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError("out of range")
    except (ValueError, AttributeError):
        logger.warning("digest_time %r 无效，使用默认 08:30",
                       settings.digest_time)
        hour, minute = 8, 30
    timezone = settings.digest_timezone or "Asia/Shanghai"
    try:
        ZoneInfo(timezone)
    except Exception:
        logger.warning("digest_timezone %r 未知，使用默认 Asia/Shanghai",
                       timezone)
        timezone = "Asia/Shanghai"
    return crontab(hour=hour, minute=minute), timezone


_digest_crontab, _digest_timezone = _digest_schedule()

celery_app = Celery("scholarfeed",
                    broker=settings.celery_broker_url,
                    backend=settings.celery_result_backend)
celery_app.conf.update(
    timezone=_digest_timezone,
    enable_utc=True,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    beat_schedule={
        # Daily digest: settings.digest_time / digest_timezone (default
        # 08:30 Asia/Shanghai). The beat key keeps its old name.
        "daily-digest-0830": {
            "task": "scheduler.tasks.generate_daily_digest",
            "schedule": _digest_crontab,
        },
        "poll-tier1-hourly": {
            "task": "scheduler.tasks.poll_tier1",
            "schedule": 3600.0,
        },
        # Feed-health sweep: every 6 h, check every enabled subscription
        # source and persist the results (see scheduler/tasks.py
        # check_all_feed_health). Same task is triggerable on demand via
        # POST /health/feeds/check.
        "feed-health-6h": {
            "task": "scheduler.tasks.check_all_feed_health",
            "schedule": 21600.0,
        },
    },
)
