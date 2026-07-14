from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import delete, select

from app.models.db import ConnectorInstance, ConnectorSyncItem, SessionLocal


def compute_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _normalize_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def get_cursor(instance: ConnectorInstance) -> datetime | None:
    if not instance.sync_cursor:
        return None
    try:
        payload = json.loads(instance.sync_cursor)
    except (json.JSONDecodeError, TypeError):
        return None
    last_synced_at = payload.get("last_synced_at")
    if not isinstance(last_synced_at, str) or not last_synced_at:
        return None
    try:
        return datetime.fromisoformat(last_synced_at.replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None)
    except ValueError:
        return None


def save_cursor(instance_id: int, cursor_dt: datetime) -> None:
    db = SessionLocal()
    try:
        inst = db.scalar(select(ConnectorInstance).where(ConnectorInstance.id == instance_id))
        if not inst:
            return
        normalized = _normalize_datetime(cursor_dt) or datetime.utcnow()
        inst.sync_cursor = json.dumps({"last_synced_at": normalized.replace(tzinfo=UTC).isoformat()})
        db.commit()
    finally:
        db.close()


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
        seen = _normalize_datetime(seen_at) or datetime.utcnow()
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
        row.last_seen_at = _normalize_datetime(seen_at) or datetime.utcnow()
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
) -> list[ConnectorSyncItem]:
    db = SessionLocal()
    try:
        started = _normalize_datetime(run_started_at) or datetime.utcnow()
        stmt = select(ConnectorSyncItem).where(
            ConnectorSyncItem.connector_instance_id == connector_instance_id,
            ConnectorSyncItem.last_seen_at < started,
        )
        if source_type:
            stmt = stmt.where(ConnectorSyncItem.source_type == source_type)
        return list(db.scalars(stmt).all())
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
