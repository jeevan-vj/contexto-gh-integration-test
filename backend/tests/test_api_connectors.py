"""Tests for connector API endpoints."""

import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.connectors.crypto import decrypt_auth_data, encrypt_auth_data
from app.models.db import ConnectorInstance, Tenant


@pytest.fixture
def connector_instance(db_session: Session, test_tenant: Tenant) -> ConnectorInstance:
    enc = encrypt_auth_data({"access_token": "test-token", "token_type": "bearer"})
    inst = ConnectorInstance(
        tenant_id=test_tenant.id,
        project_id=None,
        connector_id="github",
        display_name="Test GitHub",
        status="active",
        auth_data_encrypted=enc,
        config_json=json.dumps({"repos": ["owner/repo"], "source_types": ["repository"]}),
    )
    db_session.add(inst)
    db_session.commit()
    db_session.refresh(inst)
    return inst


class TestConnectorCatalog:
    def test_list_catalog_returns_connectors(self, client: TestClient):
        response = client.get("/api/connectors/catalog")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        ids = [c["id"] for c in data]
        assert "github" in ids
        assert "slack" in ids
        assert "jira" in ids
        assert "confluence" in ids

    def test_list_catalog_includes_implemented_flag(self, client: TestClient):
        response = client.get("/api/connectors/catalog")
        assert response.status_code == 200
        data = response.json()
        github = next(c for c in data if c["id"] == "github")
        assert github["implemented"] is True
        notion = next(c for c in data if c["id"] == "notion")
        assert notion["implemented"] is False

    def test_list_catalog_filter_by_category(self, client: TestClient):
        response = client.get("/api/connectors/catalog?category=developer")
        assert response.status_code == 200
        data = response.json()
        assert all(c["category"] == "developer" for c in data)

    def test_list_catalog_search(self, client: TestClient):
        response = client.get("/api/connectors/catalog?search=slack")
        assert response.status_code == 200
        data = response.json()
        assert len(data) >= 1
        assert any("slack" in c["name"].lower() for c in data)


class TestConnectorInstances:
    def test_list_instances_requires_auth(self, client: TestClient):
        response = client.get("/api/connectors/instances?tenant_id=1")
        assert response.status_code in (401, 403)

    def test_list_instances(
        self, client: TestClient, auth_headers: dict, connector_instance: ConnectorInstance
    ):
        response = client.get(
            f"/api/connectors/instances?tenant_id={connector_instance.tenant_id}",
            headers=auth_headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert len(data) >= 1
        assert any(i["id"] == connector_instance.id for i in data)

    def test_get_instance(
        self, client: TestClient, auth_headers: dict, connector_instance: ConnectorInstance
    ):
        response = client.get(
            f"/api/connectors/instances/{connector_instance.id}",
            headers=auth_headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == connector_instance.id
        assert data["connector_id"] == "github"
        assert data["display_name"] == "Test GitHub"

    def test_get_instance_404(
        self, client: TestClient, auth_headers: dict
    ):
        response = client.get("/api/connectors/instances/99999", headers=auth_headers)
        assert response.status_code == 404

    def test_update_instance(
        self, client: TestClient, auth_headers: dict, connector_instance: ConnectorInstance
    ):
        response = client.patch(
            f"/api/connectors/instances/{connector_instance.id}",
            headers=auth_headers,
            json={"repos": ["owner/repo2"], "source_types": ["issues"]},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["config"]["repos"] == ["owner/repo2"]
        assert data["config"]["source_types"] == ["issues"]

    def test_update_instance_channels(
        self, client: TestClient, auth_headers: dict, db_session: Session, test_tenant: Tenant
    ):
        enc = encrypt_auth_data({"access_token": "x", "token_type": "bearer"})
        inst = ConnectorInstance(
            tenant_id=test_tenant.id,
            connector_id="slack",
            display_name="Slack",
            status="active",
            auth_data_encrypted=enc,
            config_json="{}",
        )
        db_session.add(inst)
        db_session.commit()
        db_session.refresh(inst)

        response = client.patch(
            f"/api/connectors/instances/{inst.id}",
            headers=auth_headers,
            json={"channels": ["C123", "C456"]},
        )
        assert response.status_code == 200
        assert response.json()["config"]["channels"] == ["C123", "C456"]

    def test_delete_instance(
        self, client: TestClient, auth_headers: dict, connector_instance: ConnectorInstance
    ):
        with patch("app.api.connectors.delete_chunks_by_connector_instance"):
            response = client.delete(
                f"/api/connectors/instances/{connector_instance.id}",
                headers=auth_headers,
            )
        assert response.status_code == 200
        assert response.json()["status"] == "deleted"

    def test_create_token_instance_success(
        self, client: TestClient, auth_headers: dict, test_tenant: Tenant, db_session: Session
    ):
        payload = {
            "connector_id": "azure_devops",
            "tenant_id": test_tenant.id,
            "display_name": "Azure DevOps Team",
            "token": "ado-test-pat",
            "config": {"organization": "my-org", "projects": ["Core"]},
        }
        response = client.post("/api/connectors/instances", headers=auth_headers, json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["connector_id"] == "azure_devops"
        assert data["display_name"] == "Azure DevOps Team"
        assert data["config"]["organization"] == "my-org"

        inst = db_session.get(ConnectorInstance, data["id"])
        assert inst is not None
        auth = decrypt_auth_data(inst.auth_data_encrypted)
        assert auth["access_token"] == "ado-test-pat"

    def test_create_api_key_instance_success(
        self, client: TestClient, auth_headers: dict, test_tenant: Tenant
    ):
        payload = {
            "connector_id": "sharepoint",
            "tenant_id": test_tenant.id,
            "display_name": "SharePoint KB",
            "credentials": {"auth_mode": "app_credentials"},
            "config": {"sites": ["https://contoso.sharepoint.com/sites/eng"]},
        }
        response = client.post("/api/connectors/instances", headers=auth_headers, json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["connector_id"] == "sharepoint"
        assert data["config"]["sites"] == ["https://contoso.sharepoint.com/sites/eng"]

    def test_create_instance_forbidden_other_tenant(
        self, client: TestClient, auth_headers: dict, other_tenant: Tenant
    ):
        payload = {
            "connector_id": "azure_devops",
            "tenant_id": other_tenant.id,
            "token": "ado-test-pat",
            "config": {"organization": "my-org", "projects": ["Core"]},
        }
        response = client.post("/api/connectors/instances", headers=auth_headers, json=payload)
        assert response.status_code == 403

    def test_create_instance_rejects_oauth_connectors(
        self, client: TestClient, auth_headers: dict, test_tenant: Tenant
    ):
        payload = {
            "connector_id": "github",
            "tenant_id": test_tenant.id,
            "token": "gh-token",
            "config": {},
        }
        response = client.post("/api/connectors/instances", headers=auth_headers, json=payload)
        assert response.status_code == 400


class TestConnectorSync:
    def test_trigger_sync(
        self, client: TestClient, auth_headers: dict, connector_instance: ConnectorInstance
    ):
        response = client.post(
            f"/api/connectors/instances/{connector_instance.id}/sync",
            headers=auth_headers,
        )
        assert response.status_code == 200
        assert response.json()["status"] == "sync_started"

    def test_trigger_sync_404(self, client: TestClient, auth_headers: dict):
        response = client.post(
            "/api/connectors/instances/99999/sync",
            headers=auth_headers,
        )
        assert response.status_code == 404


class TestConnectorLogsAndStatus:
    def test_list_logs(
        self, client: TestClient, auth_headers: dict, connector_instance: ConnectorInstance
    ):
        response = client.get(
            f"/api/connectors/instances/{connector_instance.id}/logs",
            headers=auth_headers,
        )
        assert response.status_code == 200
        assert isinstance(response.json(), list)

    def test_get_status(
        self, client: TestClient, auth_headers: dict, connector_instance: ConnectorInstance
    ):
        response = client.get(
            f"/api/connectors/instances/{connector_instance.id}/status",
            headers=auth_headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert "is_syncing" in data


class TestM365SetupConfig:
    @pytest.mark.asyncio
    async def test_oauth_default_config_teams_is_delegated(self):
        from app.api.connectors import _fetch_display_name_and_default_config

        name, config = await _fetch_display_name_and_default_config("teams", "token", {})
        assert name
        assert config["auth_mode"] == "delegated"
        assert config["teams_channels"] == []

    @pytest.mark.asyncio
    async def test_oauth_default_config_onenote_is_delegated(self):
        from app.api.connectors import _fetch_display_name_and_default_config

        name, config = await _fetch_display_name_and_default_config("onenote", "token", {})
        assert name
        assert config["auth_mode"] == "delegated"
        assert config["onenote_sections"] == []

    def test_patch_teams_channels_sets_auth_mode_delegated(
        self, client: TestClient, auth_headers: dict, db_session: Session, test_tenant: Tenant
    ):
        enc = encrypt_auth_data({"access_token": "x", "token_type": "bearer", "refresh_token": "r"})
        inst = ConnectorInstance(
            tenant_id=test_tenant.id,
            connector_id="teams",
            display_name="Teams",
            status="active",
            auth_data_encrypted=enc,
            config_json="{}",
        )
        db_session.add(inst)
        db_session.commit()
        db_session.refresh(inst)

        channels = [{"team_id": "T1", "channel_id": "C1", "team_name": "Ops", "channel_name": "incidents"}]
        response = client.patch(
            f"/api/connectors/instances/{inst.id}",
            headers=auth_headers,
            json={"teams_channels": channels},
        )
        assert response.status_code == 200
        cfg = response.json()["config"]
        assert cfg["teams_channels"] == channels
        assert cfg["auth_mode"] == "delegated"

    def test_patch_onenote_sections_sets_auth_mode_delegated(
        self, client: TestClient, auth_headers: dict, db_session: Session, test_tenant: Tenant
    ):
        enc = encrypt_auth_data({"access_token": "x", "token_type": "bearer", "refresh_token": "r"})
        inst = ConnectorInstance(
            tenant_id=test_tenant.id,
            connector_id="onenote",
            display_name="OneNote",
            status="active",
            auth_data_encrypted=enc,
            config_json="{}",
        )
        db_session.add(inst)
        db_session.commit()
        db_session.refresh(inst)

        sections = [
            {
                "owner": "me",
                "notebook_id": "N1",
                "section_id": "S1",
                "notebook_name": "KB",
                "section_name": "Incidents",
            }
        ]
        response = client.patch(
            f"/api/connectors/instances/{inst.id}",
            headers=auth_headers,
            json={"onenote_sections": sections},
        )
        assert response.status_code == 200
        cfg = response.json()["config"]
        assert cfg["onenote_sections"] == sections
        assert cfg["auth_mode"] == "delegated"
