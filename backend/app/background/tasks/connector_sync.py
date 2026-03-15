"""Celery tasks for connector sync."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime

from celery import shared_task
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.syncers import get_syncer
from app.logging import get_logger
from app.models.db import ConnectorInstance, SessionLocal, SyncLog

logger = get_logger(__name__)


def _run_sync_core(instance_id: int, repo: str | None = None) -> None:
    """Core sync logic: load instance, run syncer, update SyncLog. Used by Celery task."""
    db = SessionLocal()
    log = None
    inst = None
    try:
        inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
        if not inst or inst.status not in ("active", "error"):
            return

        log = SyncLog(
            connector_instance_id=inst.id,
            sync_type="full" if not repo else "repo",
            status="running",
            status_message="Starting sync...",
            started_at=datetime.now(UTC),
        )
        db.add(log)
        db.commit()
        db.refresh(log)

        sync_log_id = log.id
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

        log = db.scalar(select(SyncLog).where(SyncLog.id == sync_log_id))
        inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
        if log and inst:
            log.status = "completed" if not result.errors else "completed_with_errors"
            log.items_synced = result.items_synced
            log.status_message = f"Done — {result.items_synced} items indexed"
            log.error_message = "; ".join(result.errors[:3]) if result.errors else None
            log.completed_at = datetime.now(UTC)
            inst.last_sync_at = datetime.now(UTC)
            inst.error_message = log.error_message
            db.commit()

        logger.info(
            "sync_completed",
            instance_id=instance_id,
            repo=repo,
            items=result.items_synced,
            errors=len(result.errors),
        )
    except Exception as exc:
        logger.exception("sync_failed", instance_id=instance_id, repo=repo)
        try:
            if log:
                log = db.scalar(select(SyncLog).where(SyncLog.id == log.id))
                if log:
                    log.status = "failed"
                    log.status_message = f"Failed: {str(exc)[:200]}"
                    log.error_message = str(exc)[:500]
                    log.completed_at = datetime.now(UTC)
            if inst:
                inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
                if inst:
                    inst.status = "error"
                    inst.error_message = str(exc)[:500]
            db.commit()
        except Exception:
            pass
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
    """Incremental sync from webhook (Phase 5)."""
    db = SessionLocal()
    log = None
    try:
        inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
        if not inst or inst.status != "active":
            return {"status": "skipped", "reason": "instance not active"}

        log = SyncLog(
            connector_instance_id=inst.id,
            sync_type="webhook",
            status="running",
            started_at=datetime.now(UTC),
        )
        db.add(log)
        db.commit()
        db.refresh(log)

        syncer = get_syncer(inst)
        result = asyncio.run(syncer.sync_incremental(event_type, payload))

        log.status = "completed"
        log.items_synced = result.items_synced
        log.completed_at = datetime.now(UTC)
        inst.last_sync_at = datetime.now(UTC)
        db.commit()

        return {"status": "completed", "instance_id": instance_id, "items": result.items_synced}
    except Exception as exc:
        logger.exception("webhook_sync_failed", instance_id=instance_id, event_type=event_type)
        try:
            if log:
                log = db.scalar(select(SyncLog).where(SyncLog.id == log.id))
                if log:
                    log.status = "failed"
                    log.error_message = str(exc)[:500]
                    log.completed_at = datetime.now(UTC)
                    db.commit()
        except Exception:
            pass
        raise
    finally:
        db.close()
