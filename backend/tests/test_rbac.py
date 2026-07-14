"""TDD: tenant RBAC (P6)."""

import pytest
from fastapi import HTTPException

from app.security.rbac import (
    ROLE_ADMIN,
    ROLE_CURATOR,
    ROLE_MEMBER,
    enforce_tenant_role,
    role_at_least,
)


class TestRoleAtLeast:
    def test_admin_satisfies_curator(self):
        assert role_at_least(ROLE_ADMIN, ROLE_CURATOR) is True

    def test_member_does_not_satisfies_curator(self):
        assert role_at_least(ROLE_MEMBER, ROLE_CURATOR) is False


class TestEnforceTenantRole:
    def test_allows_curator_for_ingest(self):
        enforce_tenant_role(
            tenant_id=1,
            tenant_roles={1: ROLE_CURATOR},
            minimum_role=ROLE_CURATOR,
        )

    def test_denies_member(self):
        with pytest.raises(HTTPException) as exc:
            enforce_tenant_role(
                tenant_id=1,
                tenant_roles={1: ROLE_MEMBER},
                minimum_role=ROLE_CURATOR,
            )
        assert exc.value.status_code == 403
