"""Celery Beat schedule for periodic sync."""

from app.config import get_settings

settings = get_settings()

beat_schedule: dict = {}

if settings.sync_scheduled_enabled:
    beat_schedule["sync_connectors_periodic"] = {
        "task": "app.background.tasks.connector_sync.check_and_sync_connectors",
        "schedule": settings.sync_interval_hours * 3600.0,
        "options": {"expires": 3600},
    }
