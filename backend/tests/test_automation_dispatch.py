import hashlib
import hmac
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.connectors.crypto import encrypt_auth_data
from app.models.db import Automation, ConnectorInstance, Tenant


def _github_signature(secret: str, payload: dict) -> str:
    body = json.dumps(payload).encode()
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _jira_signature(secret: str, payload: dict) -> str:
    body = json.dumps(payload).encode()
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _create_connector_instance(db_session: Session, tenant: Tenant) -> ConnectorInstance:
    instance = ConnectorInstance(
        tenant_id=tenant.id,
        connector_id="github",
        display_name="GitHub",
        status="active",
        auth_data_encrypted=encrypt_auth_data({"access_token": "gh-token", "token_type": "bearer"}),
        config_json=json.dumps({"repos": ["owner/repo"], "source_types": ["issues"]}),
    )
    db_session.add(instance)
    db_session.commit()
    db_session.refresh(instance)
    return instance


def _create_jira_connector_instance(db_session: Session, tenant: Tenant) -> ConnectorInstance:
    instance = ConnectorInstance(
        tenant_id=tenant.id,
        connector_id="jira",
        display_name="Jira",
        status="active",
        auth_data_encrypted=encrypt_auth_data({"access_token": "jira-token", "token_type": "bearer"}),
        config_json=json.dumps({"projects": ["OPS"], "base_url": "https://jira.example.com"}),
    )
    db_session.add(instance)
    db_session.commit()
    db_session.refresh(instance)
    return instance


def test_webhook_dispatches_matching_automation(
    client: TestClient,
    db_session: Session,
    test_tenant: Tenant,
):
    instance = _create_connector_instance(db_session, test_tenant)
    automation = Automation(
        tenant_id=test_tenant.id,
        project_id=None,
        connector_instance_id=instance.id,
        name="Issue triage",
        event_type="issues",
        agent_mode="triage",
        enabled=True,
    )
    automation.event_filter = {"action": "opened"}
    db_session.add(automation)
    db_session.commit()

    secret = "gh-secret"
    settings = SimpleNamespace(github_webhook_secret=secret, jira_webhook_secret="", app_env="local", use_celery=True)
    with patch("app.api.connectors.get_settings", return_value=settings), patch(
        "app.background.tasks.connector_sync.sync_connector_incremental"
    ) as mock_sync_task, patch("app.api.connectors.run_automation") as mock_run_automation:
        mock_sync_task.delay = MagicMock()
        mock_run_automation.delay = MagicMock()

        payload = {
            "action": "opened",
            "repository": {"full_name": "owner/repo"},
            "issue": {"number": 12, "title": "Checkout bug", "body": "repro details"},
        }
        body = json.dumps(payload).encode()
        response = client.post(
            "/api/webhooks/github",
            content=body,
            headers={"X-GitHub-Event": "issues", "X-Hub-Signature-256": _github_signature(secret, payload)},
        )

        assert response.status_code == 200
        assert response.json()["automation_dispatched_to"] == 1
        mock_run_automation.delay.assert_called_once_with(automation.id, "issues", payload)


def test_webhook_skips_disabled_or_mismatched_automations(
    client: TestClient,
    db_session: Session,
    test_tenant: Tenant,
):
    instance = _create_connector_instance(db_session, test_tenant)

    disabled = Automation(
        tenant_id=test_tenant.id,
        project_id=None,
        connector_instance_id=instance.id,
        name="Disabled",
        event_type="issues",
        agent_mode="triage",
        enabled=False,
    )
    disabled.event_filter = {"action": "opened"}
    mismatched = Automation(
        tenant_id=test_tenant.id,
        project_id=None,
        connector_instance_id=instance.id,
        name="Wrong action",
        event_type="issues",
        agent_mode="triage",
        enabled=True,
    )
    mismatched.event_filter = {"action": "edited"}
    db_session.add_all([disabled, mismatched])
    db_session.commit()

    secret = "gh-secret"
    settings = SimpleNamespace(github_webhook_secret=secret, jira_webhook_secret="", app_env="local", use_celery=True)
    with patch("app.api.connectors.get_settings", return_value=settings), patch(
        "app.background.tasks.connector_sync.sync_connector_incremental"
    ) as mock_sync_task, patch("app.api.connectors.run_automation") as mock_run_automation:
        mock_sync_task.delay = MagicMock()
        mock_run_automation.delay = MagicMock()

        payload = {
            "action": "opened",
            "repository": {"full_name": "owner/repo"},
            "issue": {"number": 88, "title": "Bug", "body": "details"},
        }
        body = json.dumps(payload).encode()
        response = client.post(
            "/api/webhooks/github",
            content=body,
            headers={"X-GitHub-Event": "issues", "X-Hub-Signature-256": _github_signature(secret, payload)},
        )

        assert response.status_code == 200
        assert response.json()["automation_dispatched_to"] == 0
        mock_run_automation.delay.assert_not_called()


def test_jira_webhook_dispatches_matching_automation(
    client: TestClient,
    db_session: Session,
    test_tenant: Tenant,
):
    instance = _create_jira_connector_instance(db_session, test_tenant)
    automation = Automation(
        tenant_id=test_tenant.id,
        project_id=None,
        connector_instance_id=instance.id,
        name="Jira issue triage",
        event_type="jira:issue_created",
        agent_mode="triage",
        enabled=True,
    )
    automation.event_filter = {"issue.fields.project.key": "OPS"}
    db_session.add(automation)
    db_session.commit()

    secret = "jira-secret"
    settings = SimpleNamespace(github_webhook_secret="", jira_webhook_secret=secret, app_env="local", use_celery=True)
    with patch("app.api.connectors.get_settings", return_value=settings), patch(
        "app.background.tasks.connector_sync.sync_connector_incremental"
    ) as mock_sync_task, patch("app.api.connectors.run_automation") as mock_run_automation:
        mock_sync_task.delay = MagicMock()
        mock_run_automation.delay = MagicMock()

        payload = {
            "webhookEvent": "jira:issue_created",
            "issue": {
                "key": "OPS-123",
                "fields": {
                    "project": {"key": "OPS"},
                    "summary": "Checkout outage",
                    "description": "Production checkout failing for card payments",
                },
            },
        }
        body = json.dumps(payload).encode()
        response = client.post(
            "/api/webhooks/jira",
            content=body,
            headers={"X-Jira-Event": "jira:issue_created", "X-Jira-Signature": _jira_signature(secret, payload)},
        )

        assert response.status_code == 200
        assert response.json()["automation_dispatched_to"] == 1
        mock_run_automation.delay.assert_called_once_with(automation.id, "jira:issue_created", payload)

