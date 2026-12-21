"""Tenant-scoped RBAC (P6) and per-project membership."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.db import ProjectMember

ROLE_MEMBER = "member"
ROLE_CURATOR = "curator"
ROLE_ADMIN = "admin"

ROLE_ORDER = {ROLE_MEMBER: 0, ROLE_CURATOR: 1, ROLE_ADMIN: 2}

INGEST_MINIMUM_ROLE = ROLE_CURATOR
ADMIN_MINIMUM_ROLE = ROLE_ADMIN


def role_at_least(actual: str, minimum: str) -> bool:
    return ROLE_ORDER.get(actual, -1) >= ROLE_ORDER.get(minimum, 99)


def enforce_tenant_role(
    *,
    tenant_id: int,
    tenant_roles: dict[int, str],
    minimum_role: str,
) -> None:
    actual = tenant_roles.get(tenant_id, ROLE_MEMBER)
    if not role_at_least(actual, minimum_role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires {minimum_role} role for this tenant",
        )


def is_tenant_admin(tenant_roles: dict[int, str], tenant_id: int) -> bool:
    return role_at_least(tenant_roles.get(tenant_id, ROLE_MEMBER), ROLE_ADMIN)


def load_tenant_roles_for_principal(db: Session, principal: dict) -> dict[int, str]:
    roles = principal.get("tenant_roles")
    if roles is None:
        from app.security.membership import load_tenant_roles  # noqa: PLC0415

        return load_tenant_roles(db, int(principal["id"]))
    return {int(tenant_id): role for tenant_id, role in roles.items()}


def member_project_ids(db: Session, *, user_id: int, tenant_id: int) -> list[int]:
    rows = db.scalars(
        select(ProjectMember.project_id).where(
            ProjectMember.user_id == user_id,
            ProjectMember.tenant_id == tenant_id,
        )
    ).all()
    return sorted({int(project_id) for project_id in rows})


def allowed_project_ids(
    db: Session,
    *,
    user_id: int,
    tenant_id: int,
    tenant_roles: dict[int, str],
) -> list[int] | None:
    """Projects the user may read in this tenant.

    ``None`` means every project. Tenant admins stay unrestricted. A non-admin
    with no ``project_members`` rows keeps the historical tenant-wide view.
    Any membership row limits that user to the listed projects.
    """
    if is_tenant_admin(tenant_roles, tenant_id):
        return None
    assigned = member_project_ids(db, user_id=user_id, tenant_id=tenant_id)
    if not assigned:
        return None
    return assigned


def enforce_project_access(
    db: Session,
    *,
    user_id: int,
    tenant_id: int,
    project_id: int | None,
    tenant_roles: dict[int, str] | None = None,
    principal: dict | None = None,
) -> list[int] | None:
    """Return the allow-list (``None`` if unrestricted) or raise 403."""
    if tenant_roles is None:
        if principal is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Project access denied")
        tenant_roles = load_tenant_roles_for_principal(db, principal)
    allowed = allowed_project_ids(db, user_id=user_id, tenant_id=tenant_id, tenant_roles=tenant_roles)
    if project_id is not None and allowed is not None and int(project_id) not in allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Project access denied")
    return allowed
