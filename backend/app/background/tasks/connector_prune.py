"""Celery prune stage for framework connectors (CF-4).

Beat ``check_for_pruning`` enqueues ``prune_connector_instance`` on ``connector_prune`` for
instances with a slim listing whose prune interval elapsed. The task holds the instance lock
for the whole listing, so it never overlaps a sync attempt or a webhook run.
"""

from __future__ import annotations

import asyncio

from celery import shared_task

from app.config import get_settings
from app.connectors.framework.coordination import get_coordinator
from app.connectors.framework.prune import prune_instance_by_id
from app.connectors.framework.scheduler import dispatch_due_prunes
from app.logging import get_logger
from app.models.db import SessionLocal
from app.timeutil import utc_now_naive

logger = get_logger(__name__)

PRUNE_SCHEDULER_LOCK = "check_for_pruning"
PRUNE_SCHEDULER_LOCK_TTL_SECONDS = 280


def enqueue_prune(instance_id: int) -> None:
    prune_connector_instance.delay(instance_id)


def _prune(instance_id: int) -> dict:
    db = SessionLocal()
    try:
        return asyncio.run(prune_instance_by_id(db, instance_id))
    finally:
        db.close()


@shared_task(expires=280)
def check_for_pruning() -> dict:
    coordinator = get_coordinator()
    if not coordinator.acquire_lock(PRUNE_SCHEDULER_LOCK, ttl_seconds=PRUNE_SCHEDULER_LOCK_TTL_SECONDS):
        return {"status": "locked"}
    settings = get_settings()
    db = SessionLocal()
    try:
        dispatched = dispatch_due_prunes(
            db,
            coordinator=coordinator,
            enqueue=enqueue_prune,
            now=utc_now_naive(),
            limit=settings.connector_max_dispatch_per_tick,
            fence_ttl_seconds=settings.connector_fence_ttl_seconds,
        )
        return {"status": "dispatched", "count": len(dispatched)}
    finally:
        db.close()
        coordinator.release_lock(PRUNE_SCHEDULER_LOCK)


@shared_task(acks_late=True, expires=3600)
def prune_connector_instance(instance_id: int) -> dict:
    """No retries: a failed or skipped prune is recorded and Beat retries after PRUNE_RETRY_AFTER."""
    try:
        return _prune(instance_id)
    finally:
        try:
            get_coordinator().clear_fence(instance_id, kind="prune")
        except Exception:
            logger.warning("connector_prune_fence_clear_failed", instance_id=instance_id, exc_info=True)
