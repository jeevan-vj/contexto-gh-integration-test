"""Pruning: delete ledger items that a complete slim listing no longer contains (ADR-0005).

Guards (EKR-004): nothing is deleted when any scope fails to list, or when the listing is
empty while the ledger still has items of the pruned source types (an expired token or a
permission change looks like "everything was deleted").
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.framework.interfaces import SlimConnector
from app.connectors.framework.models import SlimDocument
from app.logging import get_logger
from app.models.db import ConnectorInstance, ConnectorSyncItem
from app.timeutil import utc_now_naive
from app.vectordb.delete import delete_chunks_by_source

logger = get_logger(__name__)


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

    candidates = [row for row in rows if (row.source_name, row.source_type) not in listed]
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
