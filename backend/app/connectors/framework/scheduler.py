"""Which connector instances are due for a sync, and fenced dispatch (CF-3).

Rules for ``should_sync``:

- Only ``active`` instances. ``error`` needs a person (expired credentials), ``paused`` is a choice.
- Never while any run (attempt or webhook) is in progress.
- Never synced: due now.
- After N consecutive failed attempts: due ``min(BACKOFF_BASE_SECONDS * 2^(N-1), refresh)`` after
  the last one. The resumed attempt continues from its checkpoint.
- Otherwise: due ``refresh + jitter`` after the later of the last success and a cancel, so a
  canceled sync is not restarted on the next tick. Jitter is up to 10% of refresh, derived from
  the instance id so instances created together spread out.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.framework.attempts import NON_ATTEMPT_SYNC_TYPES
from app.connectors.framework.coordination import Coordinator
from app.connectors.framework.prune import prune_due, recently_failed_prune
from app.connectors.framework.registry import supports_pruning
from app.logging import get_logger
from app.models.db import ConnectorInstance, SyncLog

logger = get_logger(__name__)

BACKOFF_BASE_SECONDS = 300
JITTER_RATIO = 0.1
RECENT_ATTEMPTS = 10


def retry_delay_seconds(consecutive_failures: int, refresh_seconds: int) -> int:
    return min(BACKOFF_BASE_SECONDS * 2 ** (consecutive_failures - 1), refresh_seconds)


def jitter_seconds(instance_id: int, refresh_seconds: int) -> int:
    digest = hashlib.sha256(f"connector-jitter:{instance_id}".encode()).digest()
    fraction = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF
    return int(refresh_seconds * JITTER_RATIO * fraction)


def _naive_utc(value: datetime | None) -> datetime | None:
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def _ended_at(log: SyncLog) -> datetime:
    return _naive_utc(log.completed_at or log.started_at)


def should_sync(db: Session, instance: ConnectorInstance, *, now: datetime, default_refresh_seconds: int) -> bool:
    if instance.status != "active":
        return False
    running = db.scalar(
        select(SyncLog.id).where(SyncLog.connector_instance_id == instance.id, SyncLog.status == "running").limit(1)
    )
    if running is not None:
        return False

    recent = list(
        db.scalars(
            select(SyncLog)
            .where(SyncLog.connector_instance_id == instance.id, SyncLog.sync_type.not_in(NON_ATTEMPT_SYNC_TYPES))
            .order_by(SyncLog.started_at.desc(), SyncLog.id.desc())
            .limit(RECENT_ATTEMPTS)
        ).all()
    )
    if not recent:
        return True

    refresh = instance.refresh_freq_seconds or default_refresh_seconds
    failures = 0
    for log in recent:
        if log.status != "failed":
            break
        failures += 1
    if failures:
        return now >= _ended_at(recent[0]) + timedelta(seconds=retry_delay_seconds(failures, refresh))

    candidates = [_naive_utc(instance.last_sync_at)]
    if recent[0].status == "canceled" or instance.last_sync_at is None:
        candidates.append(_ended_at(recent[0]))
    base = max(value for value in candidates if value is not None)
    return now >= base + timedelta(seconds=refresh + jitter_seconds(instance.id, refresh))


def dispatch_due_instances(
    db: Session,
    *,
    coordinator: Coordinator,
    enqueue: Callable[[int], Any],
    now: datetime,
    limit: int,
    default_refresh_seconds: int,
    fence_ttl_seconds: int,
) -> list[int]:
    """Enqueue up to ``limit`` due instances, least recently synced first, each behind a fence."""
    instances = db.scalars(
        select(ConnectorInstance)
        .where(ConnectorInstance.status == "active")
        .order_by(ConnectorInstance.last_sync_at.is_not(None), ConnectorInstance.last_sync_at, ConnectorInstance.id)
    ).all()
    dispatched: list[int] = []
    for instance in instances:
        if len(dispatched) >= limit:
            break
        if not should_sync(db, instance, now=now, default_refresh_seconds=default_refresh_seconds):
            continue
        if not coordinator.set_fence(instance.id, ttl_seconds=fence_ttl_seconds):
            continue
        try:
            enqueue(instance.id)
        except Exception:
            coordinator.clear_fence(instance.id)
            logger.exception("connector_dispatch_failed", connector_instance_id=instance.id)
            continue
        dispatched.append(instance.id)
    return dispatched


def _has_running_log(db: Session, instance_id: int) -> bool:
    return (
        db.scalar(
            select(SyncLog.id).where(SyncLog.connector_instance_id == instance_id, SyncLog.status == "running").limit(1)
        )
        is not None
    )


def dispatch_due_prunes(
    db: Session,
    *,
    coordinator: Coordinator,
    enqueue: Callable[[int], Any],
    now: datetime,
    limit: int,
    fence_ttl_seconds: int,
) -> list[int]:
    """Enqueue prunes for active instances with a slim listing whose prune interval elapsed.

    Skips instances with any run in progress and instances whose last prune skipped or failed
    less than ``PRUNE_RETRY_AFTER`` ago. The prune task rechecks the lock itself.
    """
    instances = db.scalars(
        select(ConnectorInstance)
        .where(ConnectorInstance.status == "active")
        .order_by(ConnectorInstance.last_pruned_at.is_not(None), ConnectorInstance.last_pruned_at, ConnectorInstance.id)
    ).all()
    dispatched: list[int] = []
    for instance in instances:
        if len(dispatched) >= limit:
            break
        if not supports_pruning(instance.connector_id) or not prune_due(instance, now=now):
            continue
        if _has_running_log(db, instance.id) or recently_failed_prune(db, instance.id):
            continue
        if not coordinator.set_fence(instance.id, ttl_seconds=fence_ttl_seconds, kind="prune"):
            continue
        try:
            enqueue(instance.id)
        except Exception:
            coordinator.clear_fence(instance.id, kind="prune")
            logger.exception("connector_prune_dispatch_failed", connector_instance_id=instance.id)
            continue
        dispatched.append(instance.id)
    return dispatched
