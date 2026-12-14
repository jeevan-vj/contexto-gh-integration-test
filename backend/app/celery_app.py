"""Celery app for connector sync and scheduled jobs."""

from celery import Celery
from kombu import Queue

from app.config import get_settings

settings = get_settings()

app = Celery(
    "contexto",
    broker=settings.celery_broker_url,
    backend=settings.redis_url,
    include=[
        "app.background.tasks.connector_sync",
        "app.background.tasks.connector_index",
        "app.background.tasks.connector_prune",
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
    # Embedding runs on its own queue so a slow index stage never starves fetch or other jobs.
    # A worker started without -Q consumes every queue listed here.
    task_default_queue="celery",
    task_queues=(
        Queue("celery"),
        Queue("connector_fetch"),
        Queue("connector_index"),
        Queue("connector_webhook"),
        Queue("connector_prune"),
    ),
    task_routes={
        "app.background.tasks.connector_sync.sync_connector_instance": {"queue": "connector_fetch"},
        "app.background.tasks.connector_sync.sync_connector_incremental": {"queue": "connector_webhook"},
        "app.background.tasks.connector_index.index_connector_batch": {"queue": "connector_index"},
        "app.background.tasks.connector_prune.prune_connector_instance": {"queue": "connector_prune"},
    },
)

# Beat schedule loaded from celery_beat (Phase 4)
from app.background.celery_beat import beat_schedule  # noqa: E402

app.conf.beat_schedule = beat_schedule
