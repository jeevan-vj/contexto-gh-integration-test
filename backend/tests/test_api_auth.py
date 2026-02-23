import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.db import Tenant, User
from app.security.auth import hash_password


class TestRegister:
    def test_register_new_user_and_tenant(self, client: TestClient):
        response = client.post(
            "/api/auth/register",
            json={"email": "newuser@test.com", "password": "securepass123", "tenant_name": "New Tenant"},
        )
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"

    def test_register_existing_tenant(self, client: TestClient, test_tenant: Tenant):
        response = client.post(
            "/api/auth/register",
            json={"email": "another@test.com", "password": "securepass123", "tenant_name": test_tenant.name},
        )
        assert response.status_code == 200

    def test_register_duplicate_email(self, client: TestClient, test_user: User):
        response = client.post(
            "/api/auth/register",
            json={"email": test_user.email, "password": "differentpass", "tenant_name": "Another Tenant"},
        )
        assert response.status_code == 409
        assert "already in use" in response.json()["detail"]

    def test_register_invalid_email(self, client: TestClient):
        response = client.post(
            "/api/auth/register",
            json={"email": "not-an-email", "password": "securepass123", "tenant_name": "Tenant"},
        )
        assert response.status_code == 422

    def test_register_short_password(self, client: TestClient):
        response = client.post(
            "/api/auth/register",
            json={"email": "user@test.com", "password": "short", "tenant_name": "Tenant"},
        )
        assert response.status_code == 422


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
