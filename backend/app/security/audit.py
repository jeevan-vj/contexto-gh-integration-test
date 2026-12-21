"""Append-only audit log writer. Rows are inserted; updates and deletes are rejected."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.models.db import AuditLog
from app.timeutil import utc_now_naive

INITIATOR_PERSON = "person"
INITIATOR_AUTOMATION = "automation"

ACTION_CHAT_QUERY = "chat.query"
ACTION_CONNECTOR_SYNC = "connector.sync"
ACTION_WEBHOOK = "connector.webhook"
ACTION_AUTOMATION = "automation.trigger"
ACTION_INCIDENT_APPROVAL = "incident.approval"
ACTION_EXTERNAL_WRITE = "external.write"


def write_audit_log(
    db: Session,
    *,
    actor_id: int | None,
    initiator_kind: str,
    action: str,
    tenant_id: int | None = None,
    project_id: int | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    metadata: dict | None = None,
) -> AuditLog:
    if initiator_kind not in {INITIATOR_PERSON, INITIATOR_AUTOMATION}:
        raise ValueError("initiator_kind must be person or automation")
    row = AuditLog(
        actor_id=actor_id,
        initiator_kind=initiator_kind,
        action=action,
        tenant_id=tenant_id,
        project_id=project_id,
        resource_type=resource_type,
        resource_id=None if resource_id is None else str(resource_id),
        event_metadata=json.dumps(metadata) if metadata else None,
        created_at=utc_now_naive(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def audit_chat_query(
    db: Session,
    *,
    actor_id: int,
    tenant_id: int | None,
    project_id: int | None,
    resource_id: str | None = None,
    metadata: dict | None = None,
) -> AuditLog:
    return write_audit_log(
        db,
        actor_id=actor_id,
        initiator_kind=INITIATOR_PERSON,
        action=ACTION_CHAT_QUERY,
        tenant_id=tenant_id,
        project_id=project_id,
        resource_type="chat",
        resource_id=resource_id,
        metadata=metadata,
    )


def audit_connector_sync(
    db: Session,
    *,
    actor_id: int,
    tenant_id: int | None,
    project_id: int | None,
    resource_id: str | None = None,
    initiator_kind: str = INITIATOR_AUTOMATION,
    metadata: dict | None = None,
) -> AuditLog:
    return write_audit_log(
        db,
        actor_id=actor_id,
        initiator_kind=initiator_kind,
        action=ACTION_CONNECTOR_SYNC,
        tenant_id=tenant_id,
        project_id=project_id,
        resource_type="connector_instance",
        resource_id=resource_id,
        metadata=metadata,
    )


def audit_webhook(
    db: Session,
    *,
    actor_id: int,
    tenant_id: int | None,
    project_id: int | None,
    resource_id: str | None = None,
    metadata: dict | None = None,
) -> AuditLog:
    return write_audit_log(
        db,
        actor_id=actor_id,
        initiator_kind=INITIATOR_AUTOMATION,
        action=ACTION_WEBHOOK,
        tenant_id=tenant_id,
        project_id=project_id,
        resource_type="webhook",
        resource_id=resource_id,
        metadata=metadata,
    )


def audit_automation_trigger(
    db: Session,
    *,
    actor_id: int,
    tenant_id: int | None,
    project_id: int | None,
    resource_id: str | None = None,
    metadata: dict | None = None,
) -> AuditLog:
    return write_audit_log(
        db,
        actor_id=actor_id,
        initiator_kind=INITIATOR_AUTOMATION,
        action=ACTION_AUTOMATION,
        tenant_id=tenant_id,
        project_id=project_id,
        resource_type="automation",
        resource_id=resource_id,
        metadata=metadata,
    )


def audit_incident_approval(
    db: Session,
    *,
    actor_id: int,
    tenant_id: int | None,
    project_id: int | None,
    resource_id: str | None = None,
    metadata: dict | None = None,
) -> AuditLog:
    return write_audit_log(
        db,
        actor_id=actor_id,
        initiator_kind=INITIATOR_PERSON,
        action=ACTION_INCIDENT_APPROVAL,
        tenant_id=tenant_id,
        project_id=project_id,
        resource_type="incident_resolution",
        resource_id=resource_id,
        metadata=metadata,
    )


def audit_external_write(
    db: Session,
    *,
    actor_id: int,
    tenant_id: int | None,
    project_id: int | None,
    resource_id: str | None = None,
    metadata: dict | None = None,
) -> AuditLog:
    return write_audit_log(
        db,
        actor_id=actor_id,
        initiator_kind=INITIATOR_PERSON,
        action=ACTION_EXTERNAL_WRITE,
        tenant_id=tenant_id,
        project_id=project_id,
        resource_type="external",
        resource_id=resource_id,
        metadata=metadata,
    )
