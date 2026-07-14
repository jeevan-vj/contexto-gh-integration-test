"""TDD: project persona API (J1)."""

from app.models.db import Project


class TestProjectPersonaApi:
    def test_update_project_persona(self, client, auth_headers, test_tenant, test_project, db_session):
        response = client.patch(
            f"/api/tenants/{test_tenant.id}/projects/{test_project.id}",
            headers=auth_headers,
            json={"persona_prompt": "You are ShopMax L2 support. Be brief."},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["persona_prompt"] == "You are ShopMax L2 support. Be brief."

        db_session.refresh(test_project)
        assert test_project.persona_prompt == "You are ShopMax L2 support. Be brief."

    def test_update_requires_auth(self, client, test_tenant, test_project):
        response = client.patch(
            f"/api/tenants/{test_tenant.id}/projects/{test_project.id}",
            json={"persona_prompt": "x"},
        )
        assert response.status_code == 401
