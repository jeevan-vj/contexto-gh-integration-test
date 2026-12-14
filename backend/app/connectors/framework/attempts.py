"""Connector attempts: windows, checkpoint resume, counters, and atomic finalize (ADR-0005).

An attempt is a ``sync_logs`` row with ``sync_type != "webhook"``. Rules:

- The window ends at ``now`` and starts ``POLL_OVERLAP`` before the last successful window end.
- A failed or canceled attempt with a checkpoint and the same config hash is resumed: the new
  attempt reuses its window and checkpoint. After ``MAX_STALLED_RESUMES`` failed attempts in a
  row that fetched nothing, the next attempt starts fresh.
- Cursor payloads are staged on the attempt and applied to the instance only by ``try_finalize``.
- ``try_finalize`` runs once: a conditional UPDATE moves the row out of ``running`` only when
  fetching is complete and every queued batch is indexed.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.connectors.framework.models import ConnectorCheckpoint, ConnectorFailure
from app.connectors.sync_lock import SyncConflictError, fail_sync_log, get_active_sync_log
from app.models.db import ConnectorInstance, ConnectorSyncError, SyncLog
from app.timeutil import utc_now_naive

POLL_OVERLAP = timedelta(minutes=10)
MAX_STALLED_RESUMES = 3
FAILURE_MIN_COUNT = 3
FAILURE_MAX_RATIO = 0.1
CANCEL_FORCE_AFTER = timedelta(minutes=5)

RESUMABLE_STATUSES = ("failed", "canceled")
SUCCESS_STATUSES = ("completed", "completed_with_errors")
SYNCABLE_INSTANCE_STATUSES = ("active", "error")
WEBHOOK_SYNC_TYPE = "webhook"
PRUNE_SYNC_TYPE = "prune"
# sync_logs rows of these types hold the instance lock but are not attempts: no window, no checkpoint.
NON_ATTEMPT_SYNC_TYPES = (WEBHOOK_SYNC_TYPE, PRUNE_SYNC_TYPE)


def compute_config_hash(config: dict[str, Any]) -> str:
    canonical = json.dumps(config, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _attempt_query(instance_id: int):
    return select(SyncLog).where(
        SyncLog.connector_instance_id == instance_id,
        SyncLog.sync_type.not_in(NON_ATTEMPT_SYNC_TYPES),
        SyncLog.status != "running",
    )


def _resumable(recent: list[SyncLog], config_hash: str) -> SyncLog | None:
    if not recent:
        return None
    last = recent[0]
    if last.status not in RESUMABLE_STATUSES or not last.checkpoint_json or last.config_hash != config_hash:
        return None
    stalled = len(recent) >= MAX_STALLED_RESUMES and all(
        log.status in RESUMABLE_STATUSES and not log.docs_fetched for log in recent[:MAX_STALLED_RESUMES]
    )
    return None if stalled else last


def start_attempt(
    db: Session,
    instance_id: int,
    *,
    now: datetime | None = None,
    sync_type: str = "full",
) -> SyncLog:
    active = get_active_sync_log(db, instance_id)
    if active is not None:
        raise SyncConflictError(sync_log_id=active.id, status_message=active.status_message)

    inst = db.get(ConnectorInstance, instance_id)
    if inst is None:
        raise ValueError(f"Connector instance {instance_id} not found")
    if inst.status not in SYNCABLE_INSTANCE_STATUSES:
        raise ValueError(f"Cannot sync instance in '{inst.status}' state")

    now = now or utc_now_naive()
    config_hash = compute_config_hash(inst.config)
    recent = list(
        db.scalars(
            _attempt_query(instance_id).order_by(SyncLog.started_at.desc(), SyncLog.id.desc()).limit(MAX_STALLED_RESUMES)
        ).all()
    )
    resume = _resumable(recent, config_hash)

    if resume is not None:
        window_start, window_end, checkpoint_json = resume.window_start, resume.window_end or now, resume.checkpoint_json
    else:
        last_success = db.scalar(
            _attempt_query(instance_id)
            .where(SyncLog.status.in_(SUCCESS_STATUSES), SyncLog.window_end.is_not(None))
            .order_by(SyncLog.window_end.desc())
            .limit(1)
        )
        window_start = last_success.window_end - POLL_OVERLAP if last_success else None
        window_end, checkpoint_json = now, None

    log = SyncLog(
        connector_instance_id=instance_id,
        sync_type=sync_type,
        status="running",
        status_message="Resuming sync..." if resume else "Starting sync...",
        started_at=utc_now_naive(),
        window_start=window_start,
        window_end=window_end,
        config_hash=config_hash,
        checkpoint_json=checkpoint_json,
        items_synced=0,
        docs_fetched=0,
        failure_count=0,
        batches_queued=0,
        batches_done=0,
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


def _increment(db: Session, attempt_id: int, **values: Any) -> None:
    db.execute(update(SyncLog).where(SyncLog.id == attempt_id).values(**values))
    db.commit()


def save_checkpoint(db: Session, attempt_id: int, checkpoint: ConnectorCheckpoint) -> None:
    _increment(db, attempt_id, checkpoint_json=checkpoint.model_dump_json())


def stage_pending_cursor(db: Session, attempt_id: int, payload: str) -> None:
    _increment(db, attempt_id, pending_cursor_json=payload)


def update_status_message(db: Session, attempt_id: int, message: str) -> None:
    _increment(db, attempt_id, status_message=message[:512])


def add_docs_fetched(db: Session, attempt_id: int, count: int) -> None:
    _increment(db, attempt_id, docs_fetched=SyncLog.docs_fetched + count)


def mark_batch_queued(db: Session, attempt_id: int) -> int:
    """Increment ``batches_queued`` and return it as the new batch number. Only the fetch loop calls this."""
    _increment(db, attempt_id, batches_queued=SyncLog.batches_queued + 1)
    return int(db.scalar(select(SyncLog.batches_queued).where(SyncLog.id == attempt_id)) or 0)


def pending_batches(db: Session, attempt_id: int) -> tuple[str, int]:
    row = db.execute(
        select(SyncLog.status, SyncLog.batches_queued, SyncLog.batches_done).where(SyncLog.id == attempt_id)
    ).one()
    return row.status, int(row.batches_queued or 0) - int(row.batches_done or 0)


def mark_batch_done(db: Session, attempt_id: int, *, indexed: int) -> None:
    _increment(
        db,
        attempt_id,
        batches_done=SyncLog.batches_done + 1,
        items_synced=SyncLog.items_synced + indexed,
    )


def mark_fetch_complete(db: Session, attempt_id: int) -> None:
    _increment(db, attempt_id, fetch_completed_at=utc_now_naive())


def record_failure(db: Session, attempt_id: int, failure: ConnectorFailure) -> None:
    log = db.get(SyncLog, attempt_id)
    if log is None:
        return
    inst = db.get(ConnectorInstance, log.connector_instance_id)
    db.add(
        ConnectorSyncError(
            sync_log_id=attempt_id,
            connector_instance_id=log.connector_instance_id,
            tenant_id=inst.tenant_id if inst else 0,
            source_name=failure.source_name,
            entity_id=failure.entity_id,
            message=failure.message[:1024],
        )
    )
    db.execute(update(SyncLog).where(SyncLog.id == attempt_id).values(failure_count=SyncLog.failure_count + 1))
    db.commit()


def failure_threshold_exceeded(db: Session, attempt_id: int) -> tuple[bool, int, int]:
    row = db.execute(select(SyncLog.failure_count, SyncLog.docs_fetched).where(SyncLog.id == attempt_id)).one()
    failures, fetched = int(row.failure_count or 0), int(row.docs_fetched or 0)
    total = failures + fetched
    exceeded = failures > FAILURE_MIN_COUNT and total > 0 and failures / total > FAILURE_MAX_RATIO
    return exceeded, failures, total


def _failure_summary(db: Session, attempt_id: int) -> str | None:
    messages = db.scalars(
        select(ConnectorSyncError.message)
        .where(ConnectorSyncError.sync_log_id == attempt_id)
        .order_by(ConnectorSyncError.id)
        .limit(3)
    ).all()
    return "; ".join(messages)[:1000] if messages else None


def try_finalize(db: Session, attempt_id: int) -> str | None:
    """Complete the attempt if fetching and indexing are done. Returns the final status once."""
    row = db.execute(
        select(SyncLog.failure_count, SyncLog.items_synced, SyncLog.connector_instance_id).where(SyncLog.id == attempt_id)
    ).one_or_none()
    if row is None:
        return None
    status = "completed_with_errors" if row.failure_count else "completed"
    now = utc_now_naive()
    error_message = _failure_summary(db, attempt_id)
    result = db.execute(
        update(SyncLog)
        .where(
            SyncLog.id == attempt_id,
            SyncLog.status == "running",
            SyncLog.fetch_completed_at.is_not(None),
            SyncLog.batches_done >= SyncLog.batches_queued,
        )
        .values(
            status=status,
            completed_at=now,
            error_message=error_message,
            status_message=f"Done: {row.items_synced} items indexed, {row.failure_count} failures",
        )
    )
    if result.rowcount != 1:
        db.rollback()
        return None

    log = db.get(SyncLog, attempt_id)
    db.refresh(log)
    inst = db.get(ConnectorInstance, row.connector_instance_id)
    if inst is not None:
        if log.pending_cursor_json is not None:
            inst.sync_cursor = log.pending_cursor_json
        inst.last_sync_at = now
        inst.error_message = error_message
        if inst.status == "error":
            inst.status = "active"

    failing_entities = set(
        db.scalars(
            select(ConnectorSyncError.entity_id).where(
                ConnectorSyncError.sync_log_id == attempt_id,
                ConnectorSyncError.entity_id.is_not(None),
            )
        ).all()
    )
    resolve = update(ConnectorSyncError).where(
        ConnectorSyncError.connector_instance_id == row.connector_instance_id,
        ConnectorSyncError.sync_log_id != attempt_id,
        ConnectorSyncError.resolved_at.is_(None),
    )
    if failing_entities:
        resolve = resolve.where(
            (ConnectorSyncError.entity_id.is_(None)) | (ConnectorSyncError.entity_id.not_in(failing_entities))
        )
    db.execute(resolve.values(resolved_at=now))
    db.commit()
    return status


def fail_attempt(
    db: Session,
    attempt_id: int,
    *,
    error: str,
    permanent: bool,
    discard_checkpoint: bool = False,
) -> None:
    """Fail a running attempt. ``discard_checkpoint`` also applies to an attempt that already failed:
    a resume from that checkpoint would skip documents whose batch was never indexed."""
    db.rollback()
    log = db.get(SyncLog, attempt_id)
    if log is None:
        return
    if discard_checkpoint:
        _increment(db, attempt_id, checkpoint_json=None)
    db.refresh(log)
    if log.status != "running":
        return
    fail_sync_log(
        db,
        sync_log_id=attempt_id,
        instance_id=log.connector_instance_id,
        error_message=error,
        permanent=permanent,
    )


@dataclass(frozen=True)
class CancelRequest:
    sync_log_id: int
    status: str  # "cancel_requested" or "canceled"


def request_cancel(db: Session, instance_id: int, *, now: datetime | None = None) -> CancelRequest | None:
    """Set the stop signal on the running attempt. Webhook and prune runs are not attempts and cannot be canceled.

    A worker that died leaves its attempt ``running`` with nobody to read the signal. A repeated
    request ``CANCEL_FORCE_AFTER`` after the first one cancels the attempt directly.
    """
    now = now or utc_now_naive()
    attempt = db.scalar(
        select(SyncLog)
        .where(
            SyncLog.connector_instance_id == instance_id,
            SyncLog.status == "running",
            SyncLog.sync_type.not_in(NON_ATTEMPT_SYNC_TYPES),
        )
        .order_by(SyncLog.started_at.desc(), SyncLog.id.desc())
    )
    if attempt is None:
        return None
    if attempt.cancel_requested_at is None:
        _increment(db, attempt.id, cancel_requested_at=now)
        return CancelRequest(sync_log_id=attempt.id, status="cancel_requested")
    if now - attempt.cancel_requested_at >= CANCEL_FORCE_AFTER:
        cancel_attempt(db, attempt.id, reason="canceled by user (worker did not respond)")
        return CancelRequest(sync_log_id=attempt.id, status="canceled")
    return CancelRequest(sync_log_id=attempt.id, status="cancel_requested")


def stop_reason(db: Session, attempt_id: int) -> str | None:
    """Why the fetch loop must stop, or None. Reads fresh column values, not cached ORM state.

    Raises when another worker already failed the attempt (abandoned batch, stale lock).
    """
    row = db.execute(
        select(SyncLog.status, SyncLog.cancel_requested_at, ConnectorInstance.status.label("instance_status"))
        .join(ConnectorInstance, ConnectorInstance.id == SyncLog.connector_instance_id)
        .where(SyncLog.id == attempt_id)
    ).one_or_none()
    if row is None:
        return "instance deleted"
    if row.status == "canceled":
        return "canceled by user"
    if row.status != "running":
        raise RuntimeError(f"Sync attempt {attempt_id} is no longer running ({row.status})")
    if row.cancel_requested_at is not None:
        return "canceled by user"
    if row.instance_status not in SYNCABLE_INSTANCE_STATUSES:
        return f"instance is {row.instance_status}"
    return None


def cancel_attempt(db: Session, attempt_id: int, *, reason: str) -> bool:
    """Move a running attempt to ``canceled``. Keeps the checkpoint; never applies the staged cursor."""
    result = db.execute(
        update(SyncLog)
        .where(SyncLog.id == attempt_id, SyncLog.status == "running")
        .values(status="canceled", completed_at=utc_now_naive(), status_message=f"Canceled: {reason}"[:512])
    )
    db.commit()
    return result.rowcount == 1


def entity_backfill(db: Session, instance_id: int) -> dict[str, datetime | None]:
    """Earliest window start per unresolved entity failure; ``None`` means relist from scratch."""
    rows = db.execute(
        select(ConnectorSyncError.entity_id, SyncLog.window_start)
        .join(SyncLog, SyncLog.id == ConnectorSyncError.sync_log_id)
        .where(
            ConnectorSyncError.connector_instance_id == instance_id,
            ConnectorSyncError.resolved_at.is_(None),
            ConnectorSyncError.entity_id.is_not(None),
        )
    ).all()
    backfill: dict[str, datetime | None] = {}
    for entity_id, window_start in rows:
        if entity_id not in backfill:
            backfill[entity_id] = window_start
            continue
        current = backfill[entity_id]
        backfill[entity_id] = None if current is None or window_start is None else min(current, window_start)
    return backfill
