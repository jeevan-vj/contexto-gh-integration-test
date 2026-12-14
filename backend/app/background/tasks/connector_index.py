"""Celery index stage for framework connectors (CF-2).

Fetch workers store each batch in ``connector_doc_batches`` and enqueue only its id on the
``connector_index`` queue, so slow embedding never holds a source API session open.
"""

from __future__ import annotations

import asyncio

from celery import shared_task

from app.connectors.framework.batches import abandon_batch, process_batch
from app.connectors.sync_lock import PermanentSyncError, classify_sync_exception
from app.logging import get_logger
from app.models.db import SessionLocal

logger = get_logger(__name__)

INDEX_MAX_RETRIES = 5
INDEX_RETRY_BACKOFF_MAX_SECONDS = 600


def _process(batch_id: int) -> dict:
    db = SessionLocal()
    try:
        return asyncio.run(process_batch(db, batch_id))
    finally:
        db.close()


def _abandon(batch_id: int, *, error: str) -> None:
    db = SessionLocal()
    try:
        abandon_batch(db, batch_id, error=error)
    finally:
        db.close()


@shared_task(bind=True, acks_late=True, max_retries=INDEX_MAX_RETRIES, expires=86400)
def index_connector_batch(self, batch_id: int) -> dict:
    try:
        return _process(batch_id)
    except Exception as exc:
        permanent = classify_sync_exception(exc) is PermanentSyncError
        if permanent or self.request.retries >= self.max_retries:
            logger.exception("connector_index_batch_abandoned", batch_id=batch_id, permanent=permanent)
            _abandon(batch_id, error=str(exc) or type(exc).__name__)
            return {"status": "abandoned", "batch_id": batch_id}
        countdown = min(INDEX_RETRY_BACKOFF_MAX_SECONDS, 15 * 2**self.request.retries)
        raise self.retry(exc=exc, countdown=countdown) from exc


def enqueue_index_batch(batch_id: int) -> None:
    index_connector_batch.delay(batch_id)
