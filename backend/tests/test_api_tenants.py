import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.db import Project, Tenant, User


class TestCreateTenant:
    def test_create_tenant_success(self, client: TestClient, auth_headers: dict, test_user: User, db_session: Session):
        response = client.post(
            "/api/tenants",
            json={"name": "New Workspace"},
            headers=auth_headers,
        )
        assert response.status_code == 201
        data = response.json()
        assert data["name"] == "New Workspace"
        assert "id" in data

        db_session.refresh(test_user)
        tenant_ids = [t.id for t in test_user.tenants]
        assert data["id"] in tenant_ids

    def test_create_tenant_duplicate_name(self, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        response = client.post(
            "/api/tenants",
            json={"name": test_tenant.name},
            headers=auth_headers,
        )
        assert response.status_code == 400
        assert "already exists" in response.json()["detail"]

    def test_create_tenant_no_auth(self, client: TestClient):
        response = client.post(
            "/api/tenants",
            json={"name": "Unauthorized Workspace"},
        )
        assert response.status_code == 401

    def test_create_tenant_empty_name(self, client: TestClient, auth_headers: dict):
        response = client.post(
            "/api/tenants",
            json={"name": ""},
            headers=auth_headers,
        )
        assert response.status_code == 422

    def test_create_tenant_name_too_long(self, client: TestClient, auth_headers: dict):
        response = client.post(
            "/api/tenants",
            json={"name": "x" * 256},
            headers=auth_headers,
        )
        assert response.status_code == 422

    def test_create_multiple_tenants(self, client: TestClient, auth_headers: dict, test_user: User, db_session: Session):
        response1 = client.post(
            "/api/tenants",
            json={"name": "Workspace One"},
            headers=auth_headers,
        )
        assert response1.status_code == 201

        response2 = client.post(
            "/api/tenants",
            json={"name": "Workspace Two"},
            headers=auth_headers,
        )
        assert response2.status_code == 201

        db_session.refresh(test_user)
        assert len(test_user.tenants) >= 3


class TestListTenants:
    def test_list_user_tenants(self, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        response = client.get("/api/tenants", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["id"] == test_tenant.id
        assert data[0]["name"] == test_tenant.name

    def test_list_tenants_no_auth(self, client: TestClient):
        response = client.get("/api/tenants")
        assert response.status_code == 401

    def test_user_sees_only_their_tenants(self, client: TestClient, auth_headers: dict, test_tenant: Tenant, other_tenant: Tenant):
        response = client.get("/api/tenants", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        tenant_ids = [t["id"] for t in data]
        assert test_tenant.id in tenant_ids
        assert other_tenant.id not in tenant_ids


class TestListProjects:
    def test_list_projects_for_tenant(self, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project):
        response = client.get(f"/api/tenants/{test_tenant.id}/projects", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["id"] == test_project.id
        assert data[0]["name"] == test_project.name
        assert data[0]["tenant_id"] == test_tenant.id

    def test_list_projects_unauthorized_tenant(self, client: TestClient, auth_headers: dict, other_tenant: Tenant):
        response = client.get(f"/api/tenants/{other_tenant.id}/projects", headers=auth_headers)
        assert response.status_code == 200
        assert response.json() == []

    def test_list_projects_no_auth(self, client: TestClient, test_tenant: Tenant):
        response = client.get(f"/api/tenants/{test_tenant.id}/projects")
        assert response.status_code == 401

    def test_list_projects_empty(self, client: TestClient, db_session: Session, auth_headers: dict, test_tenant: Tenant):
        db_session.query(Project).filter(Project.tenant_id == test_tenant.id).delete()
        db_session.commit()

        response = client.get(f"/api/tenants/{test_tenant.id}/projects", headers=auth_headers)
        assert response.status_code == 200
        assert response.json() == []


class TestCreateProject:
    def test_create_project_success(self, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        response = client.post(
            f"/api/tenants/{test_tenant.id}/projects",
            json={"name": "New Project"},
            headers=auth_headers,
        )
        assert response.status_code == 201
        data = response.json()
        assert data["name"] == "New Project"
        assert data["tenant_id"] == test_tenant.id
        assert "id" in data

    def test_create_project_unauthorized_tenant(self, client: TestClient, auth_headers: dict, other_tenant: Tenant):
        response = client.post(
            f"/api/tenants/{other_tenant.id}/projects",
            json={"name": "Unauthorized Project"},
            headers=auth_headers,
        )
        assert response.status_code == 403

    def test_create_project_no_auth(self, client: TestClient, test_tenant: Tenant):
        response = client.post(
            f"/api/tenants/{test_tenant.id}/projects",
            json={"name": "No Auth Project"},
        )
        assert response.status_code == 401

    def test_create_project_empty_name(self, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        response = client.post(
            f"/api/tenants/{test_tenant.id}/projects",
            json={"name": ""},
            headers=auth_headers,
        )
        assert response.status_code == 422

    def test_create_project_name_too_long(self, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        response = client.post(
            f"/api/tenants/{test_tenant.id}/projects",
            json={"name": "x" * 256},
            headers=auth_headers,
        )
        assert response.status_code == 422

    def test_create_multiple_projects_same_tenant(self, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        response1 = client.post(
            f"/api/tenants/{test_tenant.id}/projects",
            json={"name": "Project One"},
            headers=auth_headers,
        )
        assert response1.status_code == 201

        response2 = client.post(
            f"/api/tenants/{test_tenant.id}/projects",
            json={"name": "Project Two"},
            headers=auth_headers,
        )
        assert response2.status_code == 201

        list_response = client.get(f"/api/tenants/{test_tenant.id}/projects", headers=auth_headers)
        assert len(list_response.json()) >= 2
