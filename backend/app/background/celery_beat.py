"""Celery Beat schedule for periodic sync and briefings."""

from app.config import get_settings

settings = get_settings()

beat_schedule: dict = {}

if settings.sync_scheduled_enabled:
    beat_schedule["sync_connectors_periodic"] = {
        "task": "app.background.tasks.connector_sync.check_and_sync_connectors",
        "schedule": settings.sync_interval_hours * 3600.0,
        "options": {"expires": 3600},
    }

# Personal briefings: check due definitions every 60s.
beat_schedule["dispatch_due_briefings"] = {
    "task": "app.background.tasks.briefing.dispatch_due_briefings",
    "schedule": 60.0,
    "options": {"expires": 55},
}
