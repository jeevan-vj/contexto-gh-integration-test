"""Celery Beat schedule for periodic sync and briefings."""

from app.config import get_settings

settings = get_settings()

beat_schedule: dict = {}

if settings.sync_scheduled_enabled:
    # Per-instance timing (refresh, jitter, failure backoff) lives in scheduler.should_sync.
    beat_schedule["check_for_connector_runs"] = {
        "task": "app.background.tasks.connector_sync.check_for_connector_runs",
        "schedule": 60.0,
        "options": {"expires": 55},
    }

# Slim-listing prunes run on connector_prune when an instance's prune interval elapsed.
beat_schedule["check_for_pruning"] = {
    "task": "app.background.tasks.connector_prune.check_for_pruning",
    "schedule": 300.0,
    "options": {"expires": 280},
}

# Personal briefings: check due definitions every 60s.
beat_schedule["dispatch_due_briefings"] = {
    "task": "app.background.tasks.briefing.dispatch_due_briefings",
    "schedule": 60.0,
    "options": {"expires": 55},
}
