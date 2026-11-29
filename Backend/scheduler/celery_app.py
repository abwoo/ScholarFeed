"""Celery app. Broker/result backend: Redis (see docker-compose.yml)."""
from celery import Celery

from api.config import settings

celery_app = Celery("scholarfeed",
                    broker=settings.celery_broker_url,
                    backend=settings.celery_result_backend)
celery_app.conf.update(
    timezone="Asia/Shanghai",
    enable_utc=True,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    beat_schedule={
        # Daily digest: 08:30 Asia/Shanghai (monitor-plan.md: 每天早上 8:30)
        "daily-digest-0830": {
            "task": "scheduler.tasks.generate_daily_digest",
            "schedule": __import__("celery.schedules", fromlist=["crontab"]).crontab(
                hour=8, minute=30),
        },
        "poll-tier1-hourly": {
            "task": "scheduler.tasks.poll_tier1",
            "schedule": 3600.0,
        },
    },
)
