"""Pruning: delete ledger items that a complete slim listing no longer contains (ADR-0005).

Guards (EKR-004): nothing is deleted when any scope fails to list, or when the listing is
empty while the ledger still has items of the pruned source types (an expired token or a
permission change looks like "everything was deleted"). Items seen after the listing started
are kept, because the listing cannot contain them.

``run_prune`` holds the instance lock through a ``sync_logs`` row of type ``prune``, so a sync
attempt or webhook never runs at the same time, and records the outcome (including why it
skipped) on that row.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.framework.attempts import PRUNE_SYNC_TYPE
from app.connectors.framework.interfaces import CheckpointedConnector, SlimConnector
from app.connectors.framework.models import SlimDocument
from app.connectors.framework.registry import build_connector
from app.connectors.sync_lock import SyncConflictError, acquire_sync_lock
from app.logging import get_logger
from app.models.db import ConnectorInstance, ConnectorSyncItem, SyncLog
from app.timeutil import utc_now_naive
from app.vectordb.delete import delete_chunks_by_source

logger = get_logger(__name__)

# After a skipped or failed prune, wait this long before listing the provider again.
PRUNE_RETRY_AFTER = timedelta(hours=1)


@dataclass
class PruneOutcome:
    removed: int = 0
    listed: int = 0
    skipped_reason: str | None = None


def prune_interval(instance: ConnectorInstance) -> timedelta:
    if instance.prune_freq_seconds:
        return timedelta(seconds=instance.prune_freq_seconds)
    return timedelta(hours=get_settings().connector_full_reconcile_interval_hours)


def prune_due(instance: ConnectorInstance, *, now: datetime) -> bool:
    if instance.last_pruned_at is None:
        return True
    return now - instance.last_pruned_at >= prune_interval(instance)


def _naive_utc(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def recently_failed_prune(db: Session, instance_id: int) -> bool:
    """True when the latest prune run did not complete and started less than PRUNE_RETRY_AFTER ago."""
    last = db.scalar(
        select(SyncLog)
        .where(SyncLog.connector_instance_id == instance_id, SyncLog.sync_type == PRUNE_SYNC_TYPE)
        .order_by(SyncLog.started_at.desc(), SyncLog.id.desc())
        .limit(1)
    )
    if last is None or last.status in ("completed", "running") or last.started_at is None:
        return False
    return utc_now_naive() - _naive_utc(last.started_at) < PRUNE_RETRY_AFTER


async def prune_instance(
    db: Session,
    instance: ConnectorInstance,
    connector: SlimConnector,
    *,
    now: datetime | None = None,
) -> PruneOutcome:
    outcome = PruneOutcome()
    source_types = set(connector.slim_source_types)
    listed: set[tuple[str, str]] = set()
    listing_started = utc_now_naive()
    try:
        async for batch in connector.list_slim_documents():
            listed.update((d.source_name, d.source_type) for d in batch)
    except Exception as exc:
        outcome.skipped_reason = f"listing failed: {exc}"[:500]
        logger.warning("connector_prune_skipped", connector_instance_id=instance.id, reason=outcome.skipped_reason)
        return outcome
    outcome.listed = len(listed)

    rows = db.scalars(
        select(ConnectorSyncItem).where(
            ConnectorSyncItem.connector_instance_id == instance.id,
            ConnectorSyncItem.source_type.in_(source_types),
        )
    ).all()
    if not listed and rows:
        outcome.skipped_reason = "empty listing with existing ledger items"
        logger.warning("connector_prune_skipped", connector_instance_id=instance.id, reason=outcome.skipped_reason)
        return outcome

    candidates = [
        row
        for row in rows
        if (row.source_name, row.source_type) not in listed
        and (row.last_seen_at is None or row.last_seen_at < listing_started)
    ]
    if candidates:
        try:
            confirmed = await connector.confirm_missing(
                [SlimDocument(source_name=row.source_name, source_type=row.source_type) for row in candidates]
            )
        except Exception as exc:
            outcome.skipped_reason = f"confirmation failed: {exc}"[:500]
            logger.warning("connector_prune_skipped", connector_instance_id=instance.id, reason=outcome.skipped_reason)
            return outcome
    else:
        confirmed = set()
    stale = [row for row in candidates if row.source_name in confirmed]
    for row in stale:
        await asyncio.to_thread(
            delete_chunks_by_source,
            tenant_id=instance.tenant_id,
            project_id=instance.project_id or 0,
            source_name=row.source_name,
            source_type=row.source_type,
        )
        db.execute(delete(ConnectorSyncItem).where(ConnectorSyncItem.id == row.id))
        outcome.removed += 1

    instance.last_pruned_at = now or utc_now_naive()
    db.commit()
    logger.info(
        "connector_prune_completed",
        connector_instance_id=instance.id,
        listed=outcome.listed,
        removed=outcome.removed,
    )
    return outcome


def _finish_prune_log(db: Session, log_id: int, *, status: str, items: int, message: str, error: str | None) -> None:
    """Close the prune row without touching instance sync fields (``last_sync_at``, status)."""
    db.execute(
        update(SyncLog)
        .where(SyncLog.id == log_id)
        .values(
            status=status,
            items_synced=items,
            status_message=message[:512],
            error_message=error[:500] if error else None,
            completed_at=utc_now_naive(),
        )
    )
    db.commit()


async def run_prune(
    db: Session,
    instance: ConnectorInstance,
    connector: SlimConnector,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {"status": "skipped", "instance_id": instance.id, "removed": 0, "listed": 0, "reason": None}
    try:
        lock = acquire_sync_lock(db, instance_id=instance.id, sync_type=PRUNE_SYNC_TYPE, status_message="Pruning...")
    except SyncConflictError:
        return result | {"reason": "sync running"}
    except ValueError as exc:
        return result | {"reason": str(exc)}

    try:
        outcome = await prune_instance(db, instance, connector, now=now)
    except Exception as exc:
        db.rollback()
        logger.exception("connector_prune_failed", connector_instance_id=instance.id)
        _finish_prune_log(db, lock.sync_log_id, status="failed", items=0, message="Prune failed", error=str(exc))
        return result | {"status": "failed", "reason": str(exc)[:500]}

    result |= {"removed": outcome.removed, "listed": outcome.listed}
    if outcome.skipped_reason:
        _finish_prune_log(
            db,
            lock.sync_log_id,
            status="completed_with_errors",
            items=0,
            message=f"Prune skipped: {outcome.skipped_reason}",
            error=outcome.skipped_reason,
        )
        return result | {"reason": outcome.skipped_reason}
    _finish_prune_log(
        db,
        lock.sync_log_id,
        status="completed",
        items=outcome.removed,
        message=f"Pruned {outcome.removed} items; {outcome.listed} still listed",
        error=None,
    )
    return result | {"status": "completed"}


async def prune_instance_by_id(
    db: Session,
    instance_id: int,
    *,
    connector_factory: Callable[[ConnectorInstance], CheckpointedConnector] = build_connector,
) -> dict[str, Any]:
    """Entry point for the prune task: rereads the instance, so a queued id cannot cross tenants."""
    instance = db.get(ConnectorInstance, instance_id)
    if instance is None:
        return {"status": "skipped", "instance_id": instance_id, "reason": "instance not found"}
    if instance.status != "active":
        return {"status": "skipped", "instance_id": instance_id, "reason": f"instance is {instance.status}"}
    connector = connector_factory(instance)
    if not isinstance(connector, SlimConnector):
        return {"status": "skipped", "instance_id": instance_id, "reason": "connector has no slim listing"}
    return await run_prune(db, instance, connector)
