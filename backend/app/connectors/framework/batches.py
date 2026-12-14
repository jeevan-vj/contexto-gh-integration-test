"""Batch dispatch and the index stage worker (ADR-0005 decision 5, CF-2).

``InlineDispatcher`` indexes in the fetch process (tests, ``USE_CELERY=false``).
``StagedBatchDispatcher`` stores each batch in ``connector_doc_batches`` and enqueues it for the
``connector_index`` queue, pausing while too many batches are pending. ``process_batch`` is the
worker side: it rereads the instance, rejects batches whose tenant differs, indexes, and lets
the last batch finalize the attempt.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from typing import Any, Protocol

from sqlalchemy.orm import Session

from app.connectors.framework import attempts
from app.connectors.framework.finalize import finalize_attempt
from app.connectors.framework.index import index_documents
from app.connectors.framework.interfaces import CheckpointedConnector
from app.connectors.framework.models import ConnectorDocument, ConnectorFailure
from app.connectors.framework.registry import build_connector
from app.logging import get_logger
from app.models.db import ConnectorDocBatch, ConnectorInstance, SyncLog

logger = get_logger(__name__)


class BatchDispatcher(Protocol):
    async def dispatch(
        self, db: Session, attempt_id: int, instance: ConnectorInstance, documents: list[ConnectorDocument]
    ) -> None: ...


class InlineDispatcher:
    async def dispatch(
        self, db: Session, attempt_id: int, instance: ConnectorInstance, documents: list[ConnectorDocument]
    ) -> None:
        attempts.mark_batch_queued(db, attempt_id)
        outcome = index_documents(db, instance, documents)
        for failure in outcome.failures:
            attempts.record_failure(db, attempt_id, failure)
        attempts.mark_batch_done(db, attempt_id, indexed=outcome.indexed)


class StagedBatchDispatcher:
    """``stall_seconds`` bounds a wait with no index progress. A waiting fetch task holds a worker
    slot, so when every slot is a waiting fetch the index tasks never run. Failing frees the slot;
    the checkpoint is kept, staged batches still index, and the next attempt resumes."""

    def __init__(
        self,
        enqueue: Callable[[int], Any],
        *,
        max_pending: int,
        poll_seconds: float,
        stall_seconds: float = 600.0,
    ) -> None:
        if max_pending < 1:
            raise ValueError("max_pending must be at least 1")
        self.enqueue = enqueue
        self.max_pending = max_pending
        self.poll_seconds = poll_seconds
        self.stall_seconds = stall_seconds

    async def dispatch(
        self, db: Session, attempt_id: int, instance: ConnectorInstance, documents: list[ConnectorDocument]
    ) -> None:
        await self._wait_for_capacity(db, attempt_id)
        batch_num = attempts.mark_batch_queued(db, attempt_id)
        batch = ConnectorDocBatch(
            sync_log_id=attempt_id,
            connector_instance_id=instance.id,
            tenant_id=instance.tenant_id,
            batch_num=batch_num,
            payload_json=json.dumps([document.model_dump(mode="json") for document in documents]),
        )
        db.add(batch)
        db.commit()
        self.enqueue(batch.id)

    async def _wait_for_capacity(self, db: Session, attempt_id: int) -> None:
        last_pending: int | None = None
        last_progress = time.monotonic()
        while True:
            status, pending = attempts.pending_batches(db, attempt_id)
            if status != "running":
                raise RuntimeError(f"Sync attempt {attempt_id} is no longer running ({status})")
            if pending < self.max_pending:
                return
            if last_pending is None or pending < last_pending:
                last_progress = time.monotonic()
            last_pending = pending
            if time.monotonic() - last_progress >= self.stall_seconds:
                raise RuntimeError(
                    f"Connector index queue stalled: {pending} batches pending for {self.stall_seconds:.0f}s"
                )
            await asyncio.sleep(self.poll_seconds)


async def process_batch(
    db: Session,
    batch_id: int,
    *,
    connector_factory: Callable[[ConnectorInstance], CheckpointedConnector] = build_connector,
) -> dict[str, Any]:
    batch = db.get(ConnectorDocBatch, batch_id)
    if batch is None:
        return {"status": "missing"}
    attempt = db.get(SyncLog, batch.sync_log_id)
    instance = db.get(ConnectorInstance, batch.connector_instance_id)
    if attempt is None or instance is None or attempt.connector_instance_id != instance.id:
        db.delete(batch)
        db.commit()
        return {"status": "rejected", "reason": "instance missing"}

    if instance.tenant_id != batch.tenant_id:
        logger.warning(
            "connector_batch_tenant_mismatch",
            batch_id=batch.id,
            connector_instance_id=instance.id,
            batch_tenant_id=batch.tenant_id,
            instance_tenant_id=instance.tenant_id,
        )
        db.delete(batch)
        db.commit()
        attempts.record_failure(
            db, attempt.id, ConnectorFailure(message=f"batch {batch_id} rejected: tenant mismatch")
        )
        attempts.mark_batch_done(db, attempt.id, indexed=0)
        return {"status": "rejected", "reason": "tenant mismatch"}

    attempt_id = attempt.id
    documents = [ConnectorDocument.model_validate(item) for item in json.loads(batch.payload_json)]
    outcome = index_documents(db, instance, documents)
    for failure in outcome.failures:
        attempts.record_failure(db, attempt_id, failure)
    db.delete(batch)
    db.commit()
    attempts.mark_batch_done(db, attempt_id, indexed=outcome.indexed)

    finalized = await finalize_attempt(db, attempt_id, lambda: connector_factory(instance))
    return {"status": "indexed", "indexed": outcome.indexed, "finalized": finalized}


def abandon_batch(db: Session, batch_id: int, *, error: str) -> None:
    """Index retries are exhausted: fail the attempt, drop its checkpoint, delete the batch."""
    batch = db.get(ConnectorDocBatch, batch_id)
    if batch is None:
        return
    attempt_id, batch_num = batch.sync_log_id, batch.batch_num
    db.delete(batch)
    db.commit()
    attempts.fail_attempt(
        db,
        attempt_id,
        error=f"Index batch {batch_num} failed: {error}"[:500],
        permanent=False,
        discard_checkpoint=True,
    )
