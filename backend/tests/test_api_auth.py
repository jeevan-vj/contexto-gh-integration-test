from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.db import Tenant, User, user_tenants
from app.security.auth import hash_password
from app.security.rbac import ROLE_ADMIN


def _registration_row_counts(db_session: Session) -> tuple[int, int, int]:
    tenant_count = db_session.scalar(select(func.count()).select_from(Tenant))
    user_count = db_session.scalar(select(func.count()).select_from(User))
    membership_count = db_session.scalar(select(func.count()).select_from(user_tenants))
    return int(tenant_count or 0), int(user_count or 0), int(membership_count or 0)


class TestRegister:
    def test_register_new_user_and_tenant(self, client: TestClient, db_session: Session):
        response = client.post(
            "/api/auth/register",
            json={"email": "newuser@test.com", "password": "securepass123", "tenant_name": "New Tenant"},
        )
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"
        assert _registration_row_counts(db_session) == (1, 1, 1)

        registered_user = db_session.scalar(select(User).where(User.email == "newuser@test.com"))
        assert registered_user is not None
        role = db_session.scalar(
            select(user_tenants.c.role).where(
                user_tenants.c.user_id == registered_user.id,
                user_tenants.c.tenant_id == registered_user.tenants[0].id,
            )
        )
        assert role == ROLE_ADMIN

    def test_register_existing_tenant_returns_stable_conflict(
        self,
        client: TestClient,
        test_tenant: Tenant,
    ):
        response = client.post(
            "/api/auth/register",
            json={"email": "another@test.com", "password": "securepass123", "tenant_name": test_tenant.name},
        )
        assert response.status_code == 409
        assert response.json() == {"detail": "Tenant name already exists"}
        assert "access_token" not in response.json()

    def test_register_existing_tenant_creates_no_user_or_membership(
        self,
        client: TestClient,
        db_session: Session,
        test_tenant: Tenant,
    ):
        counts_before = _registration_row_counts(db_session)
        tenant_memberships_before = db_session.scalar(
            select(func.count())
            .select_from(user_tenants)
            .where(user_tenants.c.tenant_id == test_tenant.id)
        )

        response = client.post(
            "/api/auth/register",
            json={"email": "blocked@test.com", "password": "securepass123", "tenant_name": test_tenant.name},
        )

        db_session.expire_all()
        assert db_session.scalar(select(User).where(User.email == "blocked@test.com")) is None
        assert _registration_row_counts(db_session) == counts_before
        tenant_memberships_after = db_session.scalar(
            select(func.count())
            .select_from(user_tenants)
            .where(user_tenants.c.tenant_id == test_tenant.id)
        )
        assert tenant_memberships_after == tenant_memberships_before
        assert response.status_code == 409

    def test_register_duplicate_email(
        self,
        client: TestClient,
        db_session: Session,
        test_user: User,
        test_tenant: Tenant,
    ):
        counts_before = _registration_row_counts(db_session)
        response = client.post(
            "/api/auth/register",
            json={"email": test_user.email, "password": "differentpass", "tenant_name": test_tenant.name},
        )
        assert response.status_code == 409
        assert response.json() == {"detail": "Email already in use"}
        assert _registration_row_counts(db_session) == counts_before

    def test_register_invalid_email(self, client: TestClient, db_session: Session):
        counts_before = _registration_row_counts(db_session)
        response = client.post(
            "/api/auth/register",
            json={"email": "not-an-email", "password": "securepass123", "tenant_name": "Tenant"},
        )
        assert response.status_code == 422
        assert _registration_row_counts(db_session) == counts_before

    def test_register_short_password(self, client: TestClient, db_session: Session):
        counts_before = _registration_row_counts(db_session)
        response = client.post(
            "/api/auth/register",
            json={"email": "user@test.com", "password": "short", "tenant_name": "Tenant"},
        )
        assert response.status_code == 422
        assert _registration_row_counts(db_session) == counts_before


class TestLogin:
    def test_login_success(self, client: TestClient, test_user: User):
        response = client.post(
            "/api/auth/login",
            json={"email": test_user.email, "password": "password123"},
        )
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data

    def test_login_wrong_password(self, client: TestClient, test_user: User):
        response = client.post(
            "/api/auth/login",
            json={"email": test_user.email, "password": "wrongpassword"},
        )
        assert response.status_code == 401
        assert "Invalid credentials" in response.json()["detail"]

    def test_login_nonexistent_user(self, client: TestClient):
        response = client.post(
            "/api/auth/login",
            json={"email": "nonexistent@test.com", "password": "anypassword"},
        )
        assert response.status_code == 401

    def test_login_invalid_email_format(self, client: TestClient):
        response = client.post(
            "/api/auth/login",
            json={"email": "invalid", "password": "password123"},
        )
        assert response.status_code == 422


class TestMe:
    def test_me_authenticated(self, client: TestClient, auth_headers: dict, test_user: User, test_tenant: Tenant):
        response = client.get("/api/auth/me", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == test_user.id
        assert data["email"] == test_user.email
        assert len(data["tenants"]) == 1
        assert data["tenants"][0]["name"] == test_tenant.name

    def test_me_no_token(self, client: TestClient):
        response = client.get("/api/auth/me")
        assert response.status_code == 401

    def test_me_invalid_token(self, client: TestClient):
        response = client.get("/api/auth/me", headers={"Authorization": "Bearer invalid_token"})
        assert response.status_code == 401

    def test_me_malformed_header(self, client: TestClient):
        response = client.get("/api/auth/me", headers={"Authorization": "NotBearer token"})
        assert response.status_code == 401
