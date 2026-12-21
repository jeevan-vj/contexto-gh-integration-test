"""Fetch loop and sync entrypoint for framework connectors (ADR-0005).

``run_attempt`` drives one attempt: load slices from the saved checkpoint, hand each batch to a
dispatcher, persist every checkpoint, then finalize and prune when due. With the staged
dispatcher the last index task finalizes instead, and ``run_attempt`` returns ``running``.
``run_connector_sync`` is the synchronous entrypoint used by Celery and the BackgroundTasks fallback.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import aclosing
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.framework import attempts
from app.connectors.framework.batches import BatchDispatcher, InlineDispatcher, StagedBatchDispatcher
from app.connectors.framework.finalize import finalize_attempt
from app.connectors.framework.interfaces import CheckpointedConnector
from app.connectors.framework.models import CheckpointDone, ConnectorFailure, DocumentBatch
from app.connectors.framework.registry import build_connector
from app.connectors.framework.runner import DEFAULT_BATCH_SIZE, ConnectorRunner
from app.connectors.sync_lock import PermanentSyncError, SyncConflictError, classify_sync_exception
from app.logging import get_logger
from app.models.db import ConnectorInstance, SessionLocal, SyncLog
from app.security.audit import INITIATOR_AUTOMATION, INITIATOR_PERSON, audit_connector_sync

logger = get_logger(__name__)


async def run_attempt(
    db: Session,
    attempt_id: int,
    *,
    connector: CheckpointedConnector,
    batch_size: int = DEFAULT_BATCH_SIZE,
    dispatcher: BatchDispatcher | None = None,
) -> str:
    attempt = db.get(SyncLog, attempt_id)
    if attempt is None:
        raise ValueError(f"Sync attempt {attempt_id} not found")
    instance = db.get(ConnectorInstance, attempt.connector_instance_id)
    if instance is None:
        raise ValueError(f"Connector instance {attempt.connector_instance_id} not found")
    window_start, window_end = attempt.window_start, attempt.window_end
    dispatcher = dispatcher or InlineDispatcher()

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
        stop: str | None = None

        while stop is None:
            stop = attempts.stop_reason(db, attempt_id)
            if stop is not None:
                break
            async with aclosing(runner.run(window_start, window_end, checkpoint)) as items:
                async for item in items:
                    if isinstance(item, DocumentBatch):
                        stop = attempts.stop_reason(db, attempt_id)
                        if stop is not None:
                            break
                        docs_fetched += len(item.documents)
                        attempts.add_docs_fetched(db, attempt_id, len(item.documents))
                        await dispatcher.dispatch(db, attempt_id, instance, item.documents)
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
            if stop is None and not checkpoint.has_more:
                break

        if stop is None:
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

    if stop is not None:
        attempts.cancel_attempt(db, attempt_id, reason=stop)
        logger.info("connector_attempt_canceled", connector_instance_id=instance.id, sync_log_id=attempt_id, reason=stop)
        return "canceled"

    inline = isinstance(dispatcher, InlineDispatcher)
    status = await finalize_attempt(db, attempt_id, prune_with=connector if inline else None)
    logger.info("connector_attempt_finished", connector_instance_id=instance.id, sync_log_id=attempt_id, status=status)
    return status or "running"


def _build_dispatcher(enqueue_batch: Callable[[int], Any] | None) -> BatchDispatcher:
    if enqueue_batch is None:
        return InlineDispatcher()
    settings = get_settings()
    return StagedBatchDispatcher(
        enqueue_batch,
        max_pending=settings.connector_max_pending_batches,
        poll_seconds=settings.connector_batch_poll_seconds,
        stall_seconds=settings.connector_batch_stall_seconds,
    )


def run_connector_sync(
    instance_id: int,
    *,
    sync_type: str = "full",
    enqueue_batch: Callable[[int], Any] | None = None,
) -> dict[str, Any]:
    """Start or resume an attempt for ``instance_id``.

    Without ``enqueue_batch`` the attempt indexes inline and finishes here. With it, batches go to
    the index queue and the last index task finalizes the attempt.
    """
    db = SessionLocal()
    try:
        inst = db.get(ConnectorInstance, instance_id)
        if inst is None:
            return {"status": "skipped", "reason": "instance not found", "instance_id": instance_id}
        audit_connector_sync(
            db,
            actor_id=inst.id,
            tenant_id=inst.tenant_id,
            project_id=inst.project_id,
            resource_id=str(inst.id),
            initiator_kind=INITIATOR_PERSON if sync_type == "manual" else INITIATOR_AUTOMATION,
            metadata={"sync_type": sync_type},
        )
        if inst.status not in attempts.SYNCABLE_INSTANCE_STATUSES:
            return {"status": "skipped", "reason": f"instance is {inst.status}", "instance_id": instance_id}
        try:
            attempt = attempts.start_attempt(db, instance_id, sync_type=sync_type)
        except SyncConflictError:
            return {"status": "skipped", "reason": "sync already running", "instance_id": instance_id}

        try:
            connector = build_connector(inst)
            dispatcher = _build_dispatcher(enqueue_batch)
            status = asyncio.run(run_attempt(db, attempt.id, connector=connector, dispatcher=dispatcher))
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
