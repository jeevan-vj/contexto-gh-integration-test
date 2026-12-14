"""Finalize an attempt and prune when due. Called by the fetch loop and by the last index task."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session

from app.connectors.framework import attempts
from app.connectors.framework.interfaces import CheckpointedConnector, SlimConnector
from app.connectors.framework.prune import prune_due, prune_instance
from app.logging import get_logger
from app.models.db import ConnectorInstance, SyncLog

logger = get_logger(__name__)


async def finalize_attempt(
    db: Session,
    attempt_id: int,
    connector_provider: Callable[[], CheckpointedConnector],
) -> str | None:
    status = attempts.try_finalize(db, attempt_id)
    if status not in attempts.SUCCESS_STATUSES:
        return status

    log = db.get(SyncLog, attempt_id)
    instance = db.get(ConnectorInstance, log.connector_instance_id) if log else None
    if log is None or instance is None or log.window_end is None:
        return status
    db.refresh(instance)
    if not prune_due(instance, now=log.window_end):
        return status
    try:
        connector = connector_provider()
        if isinstance(connector, SlimConnector):
            await prune_instance(db, instance, connector, now=log.window_end)
    except Exception:
        db.rollback()
        logger.exception("connector_prune_failed", connector_instance_id=instance.id)
    return status
