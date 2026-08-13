"""Celery tasks for connector sync."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime

from celery import shared_task
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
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
from app.models.db import ConnectorInstance, SessionLocal, SyncLog

logger = get_logger(__name__)


def _run_sync_core(instance_id: int, repo: str | None = None, sync_log_id: int | None = None) -> None:
    """Core sync logic: load instance, run syncer, update SyncLog."""
    db = SessionLocal()
    lock = None
    try:
        inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
        if not inst or inst.status not in ("active", "error"):
            return

        if sync_log_id is None:
            try:
                lock = acquire_sync_lock(
                    db,
                    instance_id=instance_id,
                    sync_type="full" if not repo else "repo",
                )
                sync_log_id = lock.sync_log_id
            except SyncConflictError:
                logger.info("sync_skipped_already_running", instance_id=instance_id)
                return

        sync_log_id = sync_log_id or lock.sync_log_id if lock else sync_log_id
        assert sync_log_id is not None
        _last_progress_time = [0.0]

        def on_progress(message: str, items_so_far: int) -> None:
            now = time.time()
            if now - _last_progress_time[0] < 3.0:
                return
            _last_progress_time[0] = now
            try:
                progress_log = db.scalar(select(SyncLog).where(SyncLog.id == sync_log_id))
                if progress_log:
                    progress_log.status_message = message[:512]
                    progress_log.items_synced = items_so_far
                    db.commit()
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass

        syncer = get_syncer(inst)
        syncer._on_progress = on_progress

        if repo and hasattr(syncer, "sync_repo"):
            result = asyncio.run(syncer.sync_repo(repo))
        else:
            result = asyncio.run(syncer.sync())

        complete_sync_log(
            db,
            sync_log_id=sync_log_id,
            items_synced=result.items_synced,
            errors=result.errors,
            instance_id=instance_id,
        )

        logger.info(
            "sync_completed",
            instance_id=instance_id,
            repo=repo,
            items=result.items_synced,
            errors=len(result.errors),
        )
    except Exception as exc:
        logger.exception("sync_failed", instance_id=instance_id, repo=repo)
        error_class = classify_sync_exception(exc)
        permanent = error_class is PermanentSyncError
        try:
            if sync_log_id is not None:
                fail_sync_log(
                    db,
                    sync_log_id=sync_log_id,
                    instance_id=instance_id,
                    error_message=str(exc),
                    permanent=permanent,
                )
        except Exception:
            pass
        if permanent:
            return
        raise
    finally:
        db.close()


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
    """Full sync of a connector instance. For GitHub with repo=None, enqueues one task per repo."""
    if repo is not None:
        _run_sync_core(instance_id, repo=repo)
        return {"status": "completed", "instance_id": instance_id, "repo": repo}

    db = SessionLocal()
    try:
        inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
        if not inst or inst.status not in ("active", "error"):
            return {"status": "skipped", "reason": "instance not active"}

        if inst.connector_id == "github":
            repos = inst.config.get("repos", [])
            if repos:
                for r in repos:
                    sync_connector_instance.delay(instance_id, repo=r)
                return {"status": "dispatched", "instance_id": instance_id, "repos": len(repos)}
    finally:
        db.close()

    _run_sync_core(instance_id, repo=None)
    return {"status": "completed", "instance_id": instance_id}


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
