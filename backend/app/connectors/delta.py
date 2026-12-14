from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import delete, select

from app.models.db import ConnectorInstance, ConnectorSyncItem, SessionLocal
from app.timeutil import utc_now_naive


@dataclass(frozen=True)
class ScopedSyncState:
    """Per-scope cursors (Jira project, Confluence space) plus the last complete snapshot time."""

    scope_cursors: dict[str, datetime] = field(default_factory=dict)
    last_full_snapshot_at: datetime | None = None


def compute_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _normalize_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def _parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return _normalize_datetime(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None


def _format_datetime(value: datetime) -> str:
    normalized = _normalize_datetime(value) or value
    return normalized.replace(tzinfo=UTC).isoformat()


def _load_cursor_payload(instance: ConnectorInstance) -> dict:
    if not instance.sync_cursor:
        return {}
    try:
        payload = json.loads(instance.sync_cursor)
    except (json.JSONDecodeError, TypeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def get_cursor(instance: ConnectorInstance) -> datetime | None:
    return _parse_datetime(_load_cursor_payload(instance).get("last_synced_at"))


def get_scoped_sync_state(instance: ConnectorInstance) -> ScopedSyncState:
    payload = _load_cursor_payload(instance)
    raw_cursors = payload.get("scope_cursors")
    scope_cursors: dict[str, datetime] = {}
    if isinstance(raw_cursors, dict):
        for scope, raw in raw_cursors.items():
            parsed = _parse_datetime(raw)
            if parsed is not None:
                scope_cursors[str(scope)] = parsed
    return ScopedSyncState(
        scope_cursors=scope_cursors,
        last_full_snapshot_at=_parse_datetime(payload.get("last_full_snapshot_at")),
    )


def build_scoped_sync_payload(
    *,
    scope_cursors: dict[str, datetime],
    last_full_snapshot_at: datetime | None,
) -> str:
    payload: dict[str, object] = {
        "scope_cursors": {scope: _format_datetime(value) for scope, value in scope_cursors.items()},
    }
    if scope_cursors:
        payload["last_synced_at"] = _format_datetime(max(scope_cursors.values()))
    if last_full_snapshot_at is not None:
        payload["last_full_snapshot_at"] = _format_datetime(last_full_snapshot_at)
    return json.dumps(payload)


def build_cursor_payload(cursor_dt: datetime) -> str:
    normalized = _normalize_datetime(cursor_dt) or utc_now_naive()
    return json.dumps({"last_synced_at": normalized.replace(tzinfo=UTC).isoformat()})


def write_cursor_payload(instance_id: int, payload: str) -> None:
    db = SessionLocal()
    try:
        inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
        if not inst:
            return
        inst.sync_cursor = payload
        db.commit()
    finally:
        db.close()


def save_scoped_sync_state(
    instance_id: int,
    *,
    scope_cursors: dict[str, datetime],
    last_full_snapshot_at: datetime | None,
) -> None:
    write_cursor_payload(
        instance_id,
        build_scoped_sync_payload(scope_cursors=scope_cursors, last_full_snapshot_at=last_full_snapshot_at),
    )


def save_cursor(instance_id: int, cursor_dt: datetime) -> None:
    write_cursor_payload(instance_id, build_cursor_payload(cursor_dt))


def record_item(
    *,
    connector_instance_id: int,
    source_name: str,
    source_type: str,
    content_hash: str,
    external_updated_at: datetime | None = None,
    seen_at: datetime | None = None,
) -> None:
    db = SessionLocal()
    try:
        row = db.scalar(
            select(ConnectorSyncItem).where(
                ConnectorSyncItem.connector_instance_id == connector_instance_id,
                ConnectorSyncItem.source_name == source_name,
                ConnectorSyncItem.source_type == source_type,
            )
        )
        seen = _normalize_datetime(seen_at) or utc_now_naive()
        external_updated = _normalize_datetime(external_updated_at)
        if row:
            row.content_hash = content_hash
            row.external_updated_at = external_updated
            row.last_seen_at = seen
        else:
            row = ConnectorSyncItem(
                connector_instance_id=connector_instance_id,
                source_name=source_name,
                source_type=source_type,
                content_hash=content_hash,
                external_updated_at=external_updated,
                last_seen_at=seen,
            )
            db.add(row)
        db.commit()
    finally:
        db.close()


def get_item_hash(
    *,
    connector_instance_id: int,
    source_name: str,
    source_type: str,
) -> str | None:
    db = SessionLocal()
    try:
        row = db.scalar(
            select(ConnectorSyncItem).where(
                ConnectorSyncItem.connector_instance_id == connector_instance_id,
                ConnectorSyncItem.source_name == source_name,
                ConnectorSyncItem.source_type == source_type,
            )
        )
        return row.content_hash if row else None
    finally:
        db.close()


def touch_item(
    *,
    connector_instance_id: int,
    source_name: str,
    source_type: str,
    seen_at: datetime | None = None,
    external_updated_at: datetime | None = None,
) -> None:
    db = SessionLocal()
    try:
        row = db.scalar(
            select(ConnectorSyncItem).where(
                ConnectorSyncItem.connector_instance_id == connector_instance_id,
                ConnectorSyncItem.source_name == source_name,
                ConnectorSyncItem.source_type == source_type,
            )
        )
        if not row:
            return
        row.last_seen_at = _normalize_datetime(seen_at) or utc_now_naive()
        if external_updated_at is not None:
            row.external_updated_at = _normalize_datetime(external_updated_at)
        db.commit()
    finally:
        db.close()


def list_unseen(
    *,
    connector_instance_id: int,
    run_started_at: datetime,
    source_type: str | None = None,
    source_name_prefix: str | None = None,
) -> list[ConnectorSyncItem]:
    db = SessionLocal()
    try:
        started = _normalize_datetime(run_started_at) or utc_now_naive()
        stmt = select(ConnectorSyncItem).where(
            ConnectorSyncItem.connector_instance_id == connector_instance_id,
            ConnectorSyncItem.last_seen_at < started,
        )
        if source_type:
            stmt = stmt.where(ConnectorSyncItem.source_type == source_type)
        if source_name_prefix:
            stmt = stmt.where(ConnectorSyncItem.source_name.startswith(source_name_prefix, autoescape=True))
        return list(db.scalars(stmt.order_by(ConnectorSyncItem.source_name)).all())
    finally:
        db.close()


def purge_item(
    *,
    connector_instance_id: int,
    source_name: str,
    source_type: str,
) -> None:
    db = SessionLocal()
    try:
        db.execute(
            delete(ConnectorSyncItem).where(
                ConnectorSyncItem.connector_instance_id == connector_instance_id,
                ConnectorSyncItem.source_name == source_name,
                ConnectorSyncItem.source_type == source_type,
            )
        )
        db.commit()
    finally:
        db.close()
