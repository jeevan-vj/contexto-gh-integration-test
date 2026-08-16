import json
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.crypto import encrypt_auth_data
from app.models.db import Automation, AutomationRun, ConnectorInstance, IncidentResolution, Tenant, User


def _seed_jira_run(db_session: Session, tenant: Tenant, user: User) -> tuple[ConnectorInstance, Automation, AutomationRun]:
    connector = ConnectorInstance(
        tenant_id=tenant.id,
        connector_id="jira",
        display_name="Jira",
        status="active",
        auth_data_encrypted=encrypt_auth_data({"access_token": "jira-token", "token_type": "bearer"}),
        config_json=json.dumps({"projects": ["OPS"], "base_url": "https://jira.example.com"}),
    )
    db_session.add(connector)
    db_session.commit()
    db_session.refresh(connector)

    automation = Automation(
        tenant_id=tenant.id,
        project_id=None,
        connector_instance_id=connector.id,
        name="Jira root cause",
        event_type="jira:issue_created",
        agent_mode="root_cause",
        enabled=True,
    )
    automation.event_filter = {"issue.fields.project.key": "OPS"}
    db_session.add(automation)
    db_session.commit()
    db_session.refresh(automation)

    run = AutomationRun(
        automation_id=automation.id,
        tenant_id=tenant.id,
        status="completed",
        trigger_summary="jira/OPS/OPS-123/jira:issue_created",
        input_text="Event: jira:issue_created",
    )
    run.output = {
        "agent_mode": "root_cause",
        "mode_summary": {"root_causes": [{"title": "DB pool saturation", "confidence": 0.78}]},
        "final_answer": {
            "answer": "Likely DB pool saturation under peak checkout load.",
            "citations": [{"id": "chunk-ops-123", "source_name": "OPS/OPS-123"}],
        },
        "verification": {"passed": True},
        "evidence_chunk_ids": ["chunk-ops-123"],
        "citations": [{"id": "chunk-ops-123", "source_name": "OPS/OPS-123"}],
    }
    db_session.add(run)
    db_session.commit()
    db_session.refresh(run)
    return connector, automation, run


def test_approve_run_persists_incident_memory_without_writeback(
    client: TestClient,
    auth_headers: dict,
    db_session: Session,
    test_tenant: Tenant,
    test_user: User,
):
    _, _, run = _seed_jira_run(db_session, test_tenant, test_user)
    with patch("app.api.incident_memory.upsert_chunks", return_value=1) as mock_upsert:
        response = client.post(
            f"/api/incident-memory/automation-runs/{run.id}/approve",
            headers=auth_headers,
            json={"publish_to_jira": False},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["automation_run_id"] == run.id
    assert payload["wrote_jira_comment"] is False
    assert payload["external_issue_key"] == "OPS-123"
    incident = db_session.scalar(
        select(IncidentResolution).where(IncidentResolution.automation_run_id == run.id)
    )
    assert incident is not None
    assert incident.external_issue_key == "OPS-123"
    assert incident.summary["answer"] == "Likely DB pool saturation under peak checkout load."
    assert incident.summary["evidence_chunk_ids"] == ["chunk-ops-123"]
    assert incident.summary["citations"][0]["id"] == "chunk-ops-123"
    assert incident.summary["verification"]["passed"] is True
    assert incident.approved_by_user_id == test_user.id
    mock_upsert.assert_called_once()
    kwargs = mock_upsert.call_args.kwargs
    assert kwargs["tenant_id"] == test_tenant.id
    assert kwargs["source_type"] == "resolved_incident"
    assert kwargs["source_name"] == f"resolved_incident_{incident.id}"
    assert kwargs["chunks"][0]["metadata"]["incident_resolution_id"] == incident.id


def test_approve_run_is_idempotent_and_enqueues_projection(
    client: TestClient,
    auth_headers: dict,
    db_session: Session,
    test_tenant: Tenant,
    test_user: User,
):
    _, _, run = _seed_jira_run(db_session, test_tenant, test_user)
    with (
        patch("app.api.incident_memory.upsert_chunks", return_value=1),
        patch("app.api.incident_memory.enqueue_context_graph_projection") as mock_proj,
    ):
        first = client.post(
            f"/api/incident-memory/automation-runs/{run.id}/approve",
            headers=auth_headers,
            json={"publish_to_jira": False},
        )
        second = client.post(
            f"/api/incident-memory/automation-runs/{run.id}/approve",
            headers=auth_headers,
            json={"publish_to_jira": False},
        )

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    incidents = db_session.scalars(
        select(IncidentResolution).where(IncidentResolution.automation_run_id == run.id)
    ).all()
    assert len(incidents) == 1
    assert incidents[0].summary["evidence_chunk_ids"] == ["chunk-ops-123"]
    assert mock_proj.call_count == 2
    assert mock_proj.call_args.kwargs["source_type"] == "resolved_incident"
    assert mock_proj.call_args.kwargs["source_name"] == f"resolved_incident_{incidents[0].id}"


def test_approve_run_can_write_back_to_jira(
    client: TestClient,
    auth_headers: dict,
    db_session: Session,
    test_tenant: Tenant,
    test_user: User,
):
    _, _, run = _seed_jira_run(db_session, test_tenant, test_user)

    fake_response = MagicMock(status_code=201)
    fake_response.json.return_value = {"id": "10001"}
    async_post = AsyncMock(return_value=fake_response)
    async_client = MagicMock()
    async_client.__aenter__.return_value = async_client
    async_client.__aexit__.return_value = AsyncMock(return_value=False)
    async_client.post = async_post

    with patch("app.api.incident_memory.httpx.AsyncClient", return_value=async_client), patch(
        "app.api.incident_memory.upsert_chunks", return_value=1
    ):
        response = client.post(
            f"/api/incident-memory/automation-runs/{run.id}/approve",
            headers=auth_headers,
            json={"publish_to_jira": True},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["automation_run_id"] == run.id
    assert payload["wrote_jira_comment"] is True
    async_post.assert_awaited_once()


def test_approve_run_forbidden_for_foreign_tenant(
    client: TestClient,
    auth_headers: dict,
    db_session: Session,
    other_tenant: Tenant,
    test_user: User,
):
    _, _, run = _seed_jira_run(db_session, other_tenant, test_user)
    response = client.post(
        f"/api/incident-memory/automation-runs/{run.id}/approve",
        headers=auth_headers,
        json={"publish_to_jira": False},
    )
    assert response.status_code == 403


def test_approve_run_returns_not_found_for_unknown_run(client: TestClient, auth_headers: dict):
    response = client.post(
        "/api/incident-memory/automation-runs/999999/approve",
        headers=auth_headers,
        json={"publish_to_jira": False},
    )
    assert response.status_code == 404
