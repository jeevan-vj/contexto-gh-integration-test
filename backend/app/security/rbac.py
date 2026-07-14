"""Tenant-scoped RBAC (P6)."""

from __future__ import annotations

from fastapi import HTTPException, status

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
