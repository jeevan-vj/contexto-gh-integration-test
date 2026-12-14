"""Connector sync locking and retry classification (STAB-008)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.db import ConnectorInstance, SyncLog

SYNC_STALE_AFTER = timedelta(hours=6)


class SyncConflictError(Exception):
    """Raised when a connector instance already has an active sync."""

    def __init__(self, *, sync_log_id: int, status_message: str | None = None) -> None:
        self.sync_log_id = sync_log_id
        self.status_message = status_message
        super().__init__("Connector sync already in progress")


@dataclass(frozen=True)
class SyncLock:
    sync_log_id: int
    instance_id: int


def get_active_sync_log(db: Session, instance_id: int) -> SyncLog | None:
    log = db.scalar(
        select(SyncLog)
        .where(SyncLog.connector_instance_id == instance_id, SyncLog.status == "running")
        .order_by(SyncLog.started_at.desc())
    )
    if log is None:
        return None

    if log.started_at:
        started = log.started_at.replace(tzinfo=UTC) if log.started_at.tzinfo is None else log.started_at
        if datetime.now(UTC) - started > SYNC_STALE_AFTER:
            log.status = "failed"
            log.status_message = (log.status_message or "")[:400] + " [stale lock cleared]"
            log.error_message = "Sync lock expired"
            log.completed_at = datetime.now(UTC)
            db.commit()
            return None
    return log


def acquire_sync_lock(
    db: Session,
    *,
    instance_id: int,
    sync_type: str,
    status_message: str = "Starting sync...",
) -> SyncLock:
    active = get_active_sync_log(db, instance_id)
    if active is not None:
        raise SyncConflictError(sync_log_id=active.id, status_message=active.status_message)

    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if inst is None:
        raise ValueError(f"Connector instance {instance_id} not found")
    if inst.status not in ("active", "error"):
        raise ValueError(f"Cannot sync instance in '{inst.status}' state")

    log = SyncLog(
        connector_instance_id=instance_id,
        sync_type=sync_type,
        status="running",
        status_message=status_message[:512],
        started_at=datetime.now(UTC),
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return SyncLock(sync_log_id=log.id, instance_id=instance_id)


def complete_sync_log(
    db: Session,
    *,
    sync_log_id: int,
    items_synced: int,
    errors: list[str],
    instance_id: int,
) -> None:
    log = db.scalar(select(SyncLog).where(SyncLog.id == sync_log_id))
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if log is None:
        return

    log.status = "completed" if not errors else "completed_with_errors"
    log.items_synced = items_synced
    log.status_message = f"Done — {items_synced} items indexed"
    log.error_message = "; ".join(errors[:3]) if errors else None
    log.completed_at = datetime.now(UTC)

    if inst is not None:
        inst.last_sync_at = datetime.now(UTC)
        inst.error_message = log.error_message
        if inst.status == "error" and not errors:
            inst.status = "active"

    db.commit()


def fail_sync_log(
    db: Session,
    *,
    sync_log_id: int,
    instance_id: int,
    error_message: str,
    permanent: bool = False,
) -> None:
    log = db.scalar(select(SyncLog).where(SyncLog.id == sync_log_id))
    inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
    if log is not None:
        log.status = "failed"
        log.status_message = f"Failed: {error_message[:200]}"
        log.error_message = error_message[:500]
        log.completed_at = datetime.now(UTC)
    if inst is not None and permanent:
        inst.status = "error"
        inst.error_message = error_message[:500]
    db.commit()


class PermanentSyncError(Exception):
    """Auth/config failures that should not be retried indefinitely."""


class TransientSyncError(Exception):
    """Network/rate-limit failures that may be retried."""


def classify_sync_exception(exc: Exception) -> type[Exception]:
    from app.connectors.graph.errors import GraphAuthError, GraphConfigError, GraphRateLimitError  # noqa: PLC0415

    if isinstance(exc, (GraphAuthError, GraphConfigError, PermanentSyncError)):
        return PermanentSyncError
    if isinstance(exc, GraphRateLimitError):
        return TransientSyncError
    message = str(exc).lower()
    if any(token in message for token in ("401", "403", "invalid_grant", "unauthorized", "forbidden")):
        return PermanentSyncError
    if any(token in message for token in ("429", "rate limit", "timeout", "temporarily unavailable")):
        return TransientSyncError
    return TransientSyncError
