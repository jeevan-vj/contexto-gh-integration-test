"""Celery tasks for connector sync."""

from __future__ import annotations

import asyncio

from celery import shared_task
from sqlalchemy import select

from app.background.tasks.connector_index import enqueue_index_batch
from app.config import get_settings
from app.connectors.framework.coordination import get_coordinator
from app.connectors.framework.fetch import run_connector_sync
from app.connectors.framework.scheduler import dispatch_due_instances
from app.connectors.sync_lock import (
    PermanentSyncError,
    SyncConflictError,
    acquire_sync_lock,
    classify_sync_exception,
    complete_sync_log,
    fail_sync_log,
)
from app.connectors.syncers import get_syncer
from app.logging import get_logger
from app.models.db import ConnectorInstance, SessionLocal
from app.security.audit import audit_webhook
from app.timeutil import utc_now_naive

logger = get_logger(__name__)


SCHEDULER_LOCK = "check_for_connector_runs"
SCHEDULER_LOCK_TTL_SECONDS = 55


def enqueue_sync(instance_id: int) -> None:
    sync_connector_instance.delay(instance_id)


def _clear_fence(instance_id: int) -> None:
    """Best effort: the fence TTL frees the instance if Redis is unreachable."""
    try:
        get_coordinator().clear_fence(instance_id)
    except Exception:
        logger.warning("connector_fence_clear_failed", instance_id=instance_id, exc_info=True)


@shared_task(expires=55)
def check_for_connector_runs() -> dict:
    """Beat, every 60s: enqueue due instances (``scheduler.should_sync``) under a cross-process lock."""
    settings = get_settings()
    if not settings.sync_scheduled_enabled:
        return {"status": "disabled"}

    coordinator = get_coordinator()
    if not coordinator.acquire_lock(SCHEDULER_LOCK, ttl_seconds=SCHEDULER_LOCK_TTL_SECONDS):
        return {"status": "locked"}
    db = SessionLocal()
    try:
        dispatched = dispatch_due_instances(
            db,
            coordinator=coordinator,
            enqueue=enqueue_sync,
            now=utc_now_naive(),
            limit=settings.connector_max_dispatch_per_tick,
            default_refresh_seconds=settings.sync_interval_hours * 3600,
            fence_ttl_seconds=settings.connector_fence_ttl_seconds,
        )
        return {"status": "dispatched", "count": len(dispatched)}
    finally:
        db.close()
        coordinator.release_lock(SCHEDULER_LOCK)


@shared_task(expires=3600)
def check_and_sync_connectors() -> dict:
    """Pre-CF-3 Beat entry. Kept so already-queued messages run the fenced scheduler."""
    return check_for_connector_runs.run()


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=600,
    max_retries=5,
    acks_late=True,
    expires=86400,
)
def sync_connector_instance(self, instance_id: int, repo: str | None = None) -> dict:
    """Start or resume a framework attempt. Retries resume from the attempt's saved checkpoint.

    ``repo`` is accepted only so messages queued before CF-1 still deserialize. GitHub repos are
    checkpoint units inside one attempt now, so a per-repo task would conflict on the attempt lock.
    """
    if repo is not None:
        logger.info("sync_repo_argument_ignored", instance_id=instance_id, repo=repo)
    enqueue_batch = enqueue_index_batch if get_settings().use_celery else None
    try:
        result = run_connector_sync(instance_id, enqueue_batch=enqueue_batch)
    except Exception:
        # A pending retry still owns the fence; the last failure releases it.
        if self.request.retries >= self.max_retries:
            _clear_fence(instance_id)
        raise
    _clear_fence(instance_id)
    return result


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=120,
    max_retries=3,
    acks_late=True,
    expires=3600,
)
def sync_connector_incremental(self, instance_id: int, event_type: str, payload: dict) -> dict:
    """Incremental sync from webhook."""
    db = SessionLocal()
    sync_log_id: int | None = None
    try:
        inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
        if not inst or inst.status != "active":
            return {"status": "skipped", "reason": "instance not active"}

        lock = acquire_sync_lock(db, instance_id=instance_id, sync_type="webhook")
        sync_log_id = lock.sync_log_id

        syncer = get_syncer(inst)
        result = asyncio.run(syncer.sync_incremental(event_type, payload))

        complete_sync_log(
            db,
            sync_log_id=sync_log_id,
            items_synced=result.items_synced,
            errors=result.errors,
            instance_id=instance_id,
        )
        audit_webhook(
            db,
            actor_id=inst.id,
            tenant_id=inst.tenant_id,
            project_id=inst.project_id,
            resource_id=event_type,
            metadata={"items_synced": result.items_synced},
        )

        return {"status": "completed", "instance_id": instance_id, "items": result.items_synced}
    except SyncConflictError:
        return {"status": "skipped", "reason": "sync already running"}
    except Exception as exc:
        logger.exception("webhook_sync_failed", instance_id=instance_id, event_type=event_type)
        error_class = classify_sync_exception(exc)
        try:
            if sync_log_id is not None:
                fail_sync_log(
                    db,
                    sync_log_id=sync_log_id,
                    instance_id=instance_id,
                    error_message=str(exc),
                    permanent=error_class is PermanentSyncError,
                )
        except Exception:
            pass
        if error_class is PermanentSyncError:
            return {"status": "failed", "reason": str(exc)}
        raise
    finally:
        db.close()
