"""Celery tasks for connector sync."""

from __future__ import annotations

import asyncio

from celery import shared_task
from sqlalchemy import select

from app.background.tasks.connector_index import enqueue_index_batch
from app.config import get_settings
from app.connectors.framework.fetch import run_connector_sync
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

logger = get_logger(__name__)


@shared_task(expires=3600)
def check_and_sync_connectors() -> dict:
    """Periodic task: enqueue sync for all active connector instances."""
    settings = get_settings()
    if not settings.sync_scheduled_enabled:
        return {"status": "disabled"}

    db = SessionLocal()
    try:
        instances = db.scalars(
            select(ConnectorInstance).where(ConnectorInstance.status == "active")
        ).all()
        for inst in instances:
            sync_connector_instance.delay(inst.id)
        return {"status": "dispatched", "count": len(instances)}
    finally:
        db.close()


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
    return run_connector_sync(instance_id, enqueue_batch=enqueue_batch)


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
