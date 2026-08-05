import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.connectors.crypto import encrypt_auth_data
from app.models.db import Automation, ConnectorInstance, Tenant


@pytest.fixture
def github_connector_instance(db_session: Session, test_tenant: Tenant) -> ConnectorInstance:
    instance = ConnectorInstance(
        tenant_id=test_tenant.id,
        connector_id="github",
        display_name="Test GitHub",
        status="active",
        auth_data_encrypted=encrypt_auth_data({"access_token": "gh-token", "token_type": "bearer"}),
        config_json=json.dumps({"repos": ["owner/repo"], "source_types": ["issues"]}),
    )
    db_session.add(instance)
    db_session.commit()
    db_session.refresh(instance)
    return instance


@pytest.fixture
def jira_connector_instance(db_session: Session, test_tenant: Tenant) -> ConnectorInstance:
    instance = ConnectorInstance(
        tenant_id=test_tenant.id,
        connector_id="jira",
        display_name="Test Jira",
        status="active",
        auth_data_encrypted=encrypt_auth_data({"access_token": "jira-token", "token_type": "bearer"}),
        config_json=json.dumps({"projects": ["OPS"], "base_url": "https://jira.example.com"}),
    )
    db_session.add(instance)
    db_session.commit()
    db_session.refresh(instance)
    return instance


def test_event_catalog_includes_jira_events(client: TestClient, auth_headers: dict):
    response = client.get("/api/automations/event-catalog", headers=auth_headers)
    assert response.status_code == 200
    catalog = response.json()
    assert "jira" in catalog
    assert "jira:issue_created" in catalog["jira"]
    assert "jira:issue_updated" in catalog["jira"]
    assert "jira:comment_created" in catalog["jira"]


def test_create_and_list_automations(
    client: TestClient,
    auth_headers: dict,
    test_tenant: Tenant,
    github_connector_instance: ConnectorInstance,
):
    response = client.post(
        "/api/automations",
        headers=auth_headers,
        json={
            "tenant_id": test_tenant.id,
            "connector_instance_id": github_connector_instance.id,
            "name": "Issue triage",
            "event_type": "issues",
            "event_filter": {"action": "opened"},
            "agent_mode": "triage",
            "enabled": True,
        },
    )
    assert response.status_code == 200
    created = response.json()
    assert created["name"] == "Issue triage"
    assert created["event_filter"]["action"] == "opened"

    listing = client.get(f"/api/automations?tenant_id={test_tenant.id}", headers=auth_headers)
    assert listing.status_code == 200
    data = listing.json()
    assert len(data) == 1
    assert data[0]["id"] == created["id"]


def test_create_jira_automation_accepts_supported_event(
    client: TestClient,
    auth_headers: dict,
    test_tenant: Tenant,
    jira_connector_instance: ConnectorInstance,
):
    response = client.post(
        "/api/automations",
        headers=auth_headers,
        json={
            "tenant_id": test_tenant.id,
            "connector_instance_id": jira_connector_instance.id,
            "name": "Jira incident triage",
            "event_type": "jira:issue_created",
            "event_filter": {"issue.fields.project.key": "OPS"},
            "agent_mode": "triage",
            "enabled": True,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["event_type"] == "jira:issue_created"


def test_create_jira_automation_rejects_unsupported_event(
    client: TestClient,
    auth_headers: dict,
    test_tenant: Tenant,
    jira_connector_instance: ConnectorInstance,
):
    response = client.post(
        "/api/automations",
        headers=auth_headers,
        json={
            "tenant_id": test_tenant.id,
            "connector_instance_id": jira_connector_instance.id,
            "name": "Jira incident triage",
            "event_type": "issues",
            "event_filter": {"issue.fields.project.key": "OPS"},
            "agent_mode": "triage",
            "enabled": True,
        },
    )
    assert response.status_code == 422
    assert "Unsupported event_type" in response.json()["detail"]


def test_create_automation_forbidden_other_tenant(
    client: TestClient,
    auth_headers: dict,
    other_tenant: Tenant,
    github_connector_instance: ConnectorInstance,
):
    response = client.post(
        "/api/automations",
        headers=auth_headers,
        json={
            "tenant_id": other_tenant.id,
            "connector_instance_id": github_connector_instance.id,
            "name": "Cross tenant",
            "event_type": "issues",
            "event_filter": {"action": "opened"},
            "agent_mode": "triage",
            "enabled": True,
        },
    )
    assert response.status_code == 403


def test_update_and_delete_automation(
    client: TestClient,
    auth_headers: dict,
    db_session: Session,
    test_tenant: Tenant,
    github_connector_instance: ConnectorInstance,
):
    automation = Automation(
        tenant_id=test_tenant.id,
        project_id=github_connector_instance.project_id,
        connector_instance_id=github_connector_instance.id,
        name="Issue triage",
        event_type="issues",
        agent_mode="triage",
        enabled=True,
    )
    automation.event_filter = {"action": "opened"}
    db_session.add(automation)
    db_session.commit()
    db_session.refresh(automation)

    update = client.patch(
        f"/api/automations/{automation.id}",
        headers=auth_headers,
        json={"enabled": False, "name": "Issue triage v2"},
    )
    assert update.status_code == 200
    assert update.json()["enabled"] is False
    assert update.json()["name"] == "Issue triage v2"

    runs = client.get(f"/api/automations/{automation.id}/runs", headers=auth_headers)
    assert runs.status_code == 200
    assert runs.json() == []

    delete = client.delete(f"/api/automations/{automation.id}", headers=auth_headers)
    assert delete.status_code == 200
    assert delete.json()["status"] == "deleted"

