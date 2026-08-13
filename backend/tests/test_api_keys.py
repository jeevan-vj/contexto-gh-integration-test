"""STAB-004: API key RBAC, revoke, and project validation."""

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models.db import ApiKey, Project, Tenant, User, user_tenants
from app.security.api_keys import generate_api_key
from app.security.rbac import ROLE_CURATOR, ROLE_MEMBER


def _set_role(db: Session, user: User, tenant: Tenant, role: str) -> None:
    db.execute(
        update(user_tenants)
        .where(user_tenants.c.user_id == user.id, user_tenants.c.tenant_id == tenant.id)
        .values(role=role)
    )
    db.commit()


class TestApiKeyRbac:
    def test_member_denied_create_list_revoke(
        self,
        client,
        db_session: Session,
        test_tenant: Tenant,
        test_user: User,
        auth_headers: dict,
    ):
        _set_role(db_session, test_user, test_tenant, ROLE_MEMBER)

        create = client.post(
            f"/api/tenants/{test_tenant.id}/api-keys",
            headers=auth_headers,
            json={"name": "member-key"},
        )
        assert create.status_code == 403

        listing = client.get(f"/api/tenants/{test_tenant.id}/api-keys", headers=auth_headers)
        assert listing.status_code == 403

        full_key, key_hash, key_prefix = generate_api_key()
        record = ApiKey(
            tenant_id=test_tenant.id,
            user_id=test_user.id,
            name="preexisting",
            key_hash=key_hash,
            key_prefix=key_prefix,
        )
        db_session.add(record)
        db_session.commit()
        db_session.refresh(record)

        revoke = client.delete(
            f"/api/tenants/{test_tenant.id}/api-keys/{record.id}",
            headers=auth_headers,
        )
        assert revoke.status_code == 403
        assert full_key  # keep generated key referenced for lint clarity

    def test_curator_can_create_list_revoke(
        self,
        client,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
        test_user: User,
        auth_headers: dict,
    ):
        _set_role(db_session, test_user, test_tenant, ROLE_CURATOR)

        created = client.post(
            f"/api/tenants/{test_tenant.id}/api-keys",
            headers=auth_headers,
            json={"name": "curator-key", "project_id": test_project.id},
        )
        assert created.status_code == 201
        body = created.json()
        assert body["api_key"].startswith("ctxo_")
        assert body["project_id"] == test_project.id
        key_id = body["id"]

        listing = client.get(f"/api/tenants/{test_tenant.id}/api-keys", headers=auth_headers)
        assert listing.status_code == 200
        assert any(k["id"] == key_id and k["is_active"] is True for k in listing.json())

        revoked = client.delete(
            f"/api/tenants/{test_tenant.id}/api-keys/{key_id}",
            headers=auth_headers,
        )
        assert revoked.status_code == 200
        assert revoked.json()["is_active"] is False

        listing_after = client.get(f"/api/tenants/{test_tenant.id}/api-keys", headers=auth_headers)
        assert listing_after.status_code == 200
        assert any(k["id"] == key_id and k["is_active"] is False for k in listing_after.json())

    def test_admin_can_create_api_key(
        self,
        client,
        test_tenant: Tenant,
        auth_headers: dict,
    ):
        # test_user fixture defaults to admin
        created = client.post(
            f"/api/tenants/{test_tenant.id}/api-keys",
            headers=auth_headers,
            json={"name": "admin-key"},
        )
        assert created.status_code == 201
        assert created.json()["tenant_id"] == test_tenant.id

    def test_create_rejects_foreign_project_id(
        self,
        client,
        db_session: Session,
        test_tenant: Tenant,
        other_tenant: Tenant,
        auth_headers: dict,
    ):
        foreign_project = Project(name="Foreign", tenant_id=other_tenant.id)
        db_session.add(foreign_project)
        db_session.commit()
        db_session.refresh(foreign_project)

        response = client.post(
            f"/api/tenants/{test_tenant.id}/api-keys",
            headers=auth_headers,
            json={"name": "bad-scope", "project_id": foreign_project.id},
        )
        assert response.status_code == 422
        assert "project" in response.json()["detail"].lower()

    def test_create_rejects_unknown_project_id(
        self,
        client,
        test_tenant: Tenant,
        auth_headers: dict,
    ):
        response = client.post(
            f"/api/tenants/{test_tenant.id}/api-keys",
            headers=auth_headers,
            json={"name": "missing-project", "project_id": 999_999},
        )
        assert response.status_code == 422

    def test_revoke_unknown_key_returns_404(
        self,
        client,
        test_tenant: Tenant,
        auth_headers: dict,
    ):
        response = client.delete(
            f"/api/tenants/{test_tenant.id}/api-keys/999999",
            headers=auth_headers,
        )
        assert response.status_code == 404
