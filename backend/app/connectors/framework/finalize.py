"""Finalize an attempt. With inline indexing (Celery off) also prune when due.

With Celery on, the last index task finalizes and Beat ``check_for_pruning`` schedules pruning
on ``connector_prune``, so a slim listing never runs on an index worker.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.connectors.framework import attempts
from app.connectors.framework.interfaces import CheckpointedConnector, SlimConnector
from app.connectors.framework.prune import prune_due, recently_failed_prune, run_prune
from app.models.db import ConnectorInstance, SyncLog


async def finalize_attempt(
    db: Session,
    attempt_id: int,
    *,
    prune_with: CheckpointedConnector | None = None,
) -> str | None:
    status = attempts.try_finalize(db, attempt_id)
    if status not in attempts.SUCCESS_STATUSES or not isinstance(prune_with, SlimConnector):
        return status

    log = db.get(SyncLog, attempt_id)
    instance = db.get(ConnectorInstance, log.connector_instance_id) if log else None
    if log is None or instance is None or log.window_end is None:
        return status
    db.refresh(instance)
    if prune_due(instance, now=log.window_end) and not recently_failed_prune(db, instance.id):
        await run_prune(db, instance, prune_with, now=log.window_end)
    return status
