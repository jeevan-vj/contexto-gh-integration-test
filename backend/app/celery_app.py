"""Celery app for connector sync and scheduled jobs."""

from celery import Celery

from app.config import get_settings

settings = get_settings()

app = Celery(
    "contexto",
    broker=settings.celery_broker_url,
    backend=settings.redis_url,
    include=[
        "app.background.tasks.connector_sync",
        "app.background.tasks.automation",
        "app.background.tasks.briefing",
        "app.background.tasks.kg",
        "app.background.tasks.context_graph",
        "app.background.tasks.reindex",
        "app.background.tasks.ingest",
    ],
)

app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # Onyx-style: tasks expire to avoid unbounded queue growth
    result_expires=86400,
)

# Beat schedule loaded from celery_beat (Phase 4)
from app.background.celery_beat import beat_schedule  # noqa: E402

app.conf.beat_schedule = beat_schedule
