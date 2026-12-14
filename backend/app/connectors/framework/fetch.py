"""Fetch loop and sync entrypoint for framework connectors (ADR-0005).

``run_attempt`` drives one attempt: load slices from the saved checkpoint, index each batch,
persist every checkpoint, then finalize and prune when due. ``run_connector_sync`` is the
synchronous entrypoint used by Celery and the BackgroundTasks fallback.
"""

from __future__ import annotations

import asyncio
from contextlib import aclosing
from typing import Any

from sqlalchemy.orm import Session

from app.connectors.framework import attempts
from app.connectors.framework.index import index_documents
from app.connectors.framework.interfaces import CheckpointedConnector, SlimConnector
from app.connectors.framework.models import CheckpointDone, ConnectorFailure, DocumentBatch
from app.connectors.framework.prune import prune_due, prune_instance
from app.connectors.framework.registry import build_connector
from app.connectors.framework.runner import DEFAULT_BATCH_SIZE, ConnectorRunner
from app.connectors.sync_lock import PermanentSyncError, SyncConflictError, classify_sync_exception
from app.logging import get_logger
from app.models.db import ConnectorInstance, SessionLocal, SyncLog

logger = get_logger(__name__)


async def run_attempt(
    db: Session,
    attempt_id: int,
    *,
    connector: CheckpointedConnector,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> str:
    attempt = db.get(SyncLog, attempt_id)
    if attempt is None:
        raise ValueError(f"Sync attempt {attempt_id} not found")
    instance = db.get(ConnectorInstance, attempt.connector_instance_id)
    if instance is None:
        raise ValueError(f"Connector instance {attempt.connector_instance_id} not found")
    window_start, window_end = attempt.window_start, attempt.window_end

    try:
        checkpoint = (
            connector.validate_checkpoint_json(attempt.checkpoint_json)
            if attempt.checkpoint_json
            else connector.build_dummy_checkpoint()
        )
        connector.entity_backfill = attempts.entity_backfill(db, instance.id)
        connector.progress = lambda message: attempts.update_status_message(db, attempt_id, message)
        runner = ConnectorRunner(connector, batch_size=batch_size)
        docs_fetched = 0

        while True:
            async with aclosing(runner.run(window_start, window_end, checkpoint)) as items:
                async for item in items:
                    if isinstance(item, DocumentBatch):
                        docs_fetched += len(item.documents)
                        attempts.add_docs_fetched(db, attempt_id, len(item.documents))
                        attempts.mark_batch_queued(db, attempt_id)
                        outcome = index_documents(db, instance, item.documents)
                        for failure in outcome.failures:
                            attempts.record_failure(db, attempt_id, failure)
                        attempts.mark_batch_done(db, attempt_id, indexed=outcome.indexed)
                        connector.report_progress(f"Fetched {docs_fetched} documents")
                    elif isinstance(item, ConnectorFailure):
                        attempts.record_failure(db, attempt_id, item)
                    elif isinstance(item, CheckpointDone):
                        checkpoint = item.checkpoint
                        attempts.save_checkpoint(db, attempt_id, checkpoint)
                        if connector.pending_cursor is not None:
                            attempts.stage_pending_cursor(db, attempt_id, connector.pending_cursor)
                        if connector.enforce_failure_threshold:
                            exceeded, failures, total = attempts.failure_threshold_exceeded(db, attempt_id)
                            if exceeded:
                                raise RuntimeError(f"Connector attempt has too many failures ({failures} of {total})")
            if not checkpoint.has_more:
                break

        attempts.mark_fetch_complete(db, attempt_id)
    except Exception as exc:
        permanent = classify_sync_exception(exc) is PermanentSyncError
        logger.exception(
            "connector_attempt_failed",
            connector_instance_id=instance.id,
            sync_log_id=attempt_id,
            permanent=permanent,
        )
        attempts.fail_attempt(db, attempt_id, error=str(exc) or type(exc).__name__, permanent=permanent)
        raise

    status = attempts.try_finalize(db, attempt_id)
    if status in attempts.SUCCESS_STATUSES and isinstance(connector, SlimConnector):
        db.refresh(instance)
        if prune_due(instance, now=window_end):
            try:
                await prune_instance(db, instance, connector, now=window_end)
            except Exception:
                db.rollback()
                logger.exception("connector_prune_failed", connector_instance_id=instance.id)
    logger.info("connector_attempt_finished", connector_instance_id=instance.id, sync_log_id=attempt_id, status=status)
    return status or "running"


def run_connector_sync(instance_id: int, *, sync_type: str = "full") -> dict[str, Any]:
    """Start or resume an attempt for ``instance_id`` and run it to completion in this process."""
    db = SessionLocal()
    try:
        inst = db.get(ConnectorInstance, instance_id)
        if inst is None:
            return {"status": "skipped", "reason": "instance not found", "instance_id": instance_id}
        if inst.status not in attempts.SYNCABLE_INSTANCE_STATUSES:
            return {"status": "skipped", "reason": f"instance is {inst.status}", "instance_id": instance_id}
        try:
            attempt = attempts.start_attempt(db, instance_id, sync_type=sync_type)
        except SyncConflictError:
            return {"status": "skipped", "reason": "sync already running", "instance_id": instance_id}

        try:
            connector = build_connector(inst)
            status = asyncio.run(run_attempt(db, attempt.id, connector=connector))
        except Exception as exc:
            permanent = classify_sync_exception(exc) is PermanentSyncError
            attempts.fail_attempt(db, attempt.id, error=str(exc) or type(exc).__name__, permanent=permanent)
            if permanent:
                return {
                    "status": "failed",
                    "permanent": True,
                    "instance_id": instance_id,
                    "sync_log_id": attempt.id,
                    "error": str(exc)[:500],
                }
            raise
        return {"status": status, "instance_id": instance_id, "sync_log_id": attempt.id}
    finally:
        db.close()
