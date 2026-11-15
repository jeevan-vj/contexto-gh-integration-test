"""User–tenant membership helpers."""

from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.db import user_tenants
from app.security.rbac import ROLE_ADMIN, ROLE_MEMBER


def load_tenant_roles(db: Session, user_id: int) -> dict[int, str]:
    rows = db.execute(
        select(user_tenants.c.tenant_id, user_tenants.c.role).where(user_tenants.c.user_id == user_id)
    ).all()
    return {int(tenant_id): (role or ROLE_MEMBER) for tenant_id, role in rows}


def set_user_tenant_role(db: Session, *, user_id: int, tenant_id: int, role: str) -> None:
    db.execute(
        update(user_tenants)
        .where(user_tenants.c.user_id == user_id, user_tenants.c.tenant_id == tenant_id)
        .values(role=role)
    )


def membership_role_for_new_tenant(*, is_new_tenant: bool) -> str:
    if not is_new_tenant:
        raise ValueError("Self-registration cannot assign membership in an existing tenant")
    return ROLE_ADMIN
