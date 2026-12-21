"""Read-only audit log. PUT, PATCH and DELETE are not registered."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.db import AuditLog
from app.security.rbac import ADMIN_MINIMUM_ROLE, enforce_tenant_role
from app.security.tenant import enforce_tenant_access
from app.timeutil import utc_isoformat

router = APIRouter(prefix="/api/audit", tags=["audit"])


def _row_out(row: AuditLog) -> dict:
    return {
        "id": row.id,
        "actor_id": row.actor_id,
        "initiator_kind": row.initiator_kind,
        "action": row.action,
        "tenant_id": row.tenant_id,
        "project_id": row.project_id,
        "resource_type": row.resource_type,
        "resource_id": row.resource_id,
        "metadata": row.event_metadata,
        "created_at": utc_isoformat(row.created_at) if row.created_at else None,
    }


@router.get("")
def list_audit(
    tenant_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    enforce_tenant_role(
        tenant_id=tenant_id,
        tenant_roles=current_user.get("tenant_roles", {}),
        minimum_role=ADMIN_MINIMUM_ROLE,
    )
    rows = db.scalars(
        select(AuditLog).where(AuditLog.tenant_id == tenant_id).order_by(AuditLog.id.desc())
    ).all()
    return {"items": [_row_out(row) for row in rows]}
