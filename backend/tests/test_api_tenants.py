import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.db import Project, Tenant, User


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
