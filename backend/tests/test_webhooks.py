import hashlib
import hmac
import json
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient


def _github_signature(secret: str, payload_bytes: bytes) -> str:
    digest = hmac.new(secret.encode(), payload_bytes, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _jira_signature(secret: str, payload_bytes: bytes) -> str:
    return hmac.new(secret.encode(), payload_bytes, hashlib.sha256).hexdigest()


def test_github_webhook_missing_signature_rejected(client: TestClient):
    payload = {"action": "opened", "repository": {"full_name": "owner/repo"}}
    settings = SimpleNamespace(github_webhook_secret="gh-secret", app_env="production", use_celery=False)
    with patch("app.api.connectors.get_settings", return_value=settings):
        response = client.post("/api/webhooks/github", json=payload, headers={"X-GitHub-Event": "issues"})
    assert response.status_code == 401


def test_github_webhook_invalid_signature_rejected(client: TestClient):
    payload = {"action": "opened", "repository": {"full_name": "owner/repo"}}
    body = json.dumps(payload).encode()
    settings = SimpleNamespace(github_webhook_secret="gh-secret", app_env="production", use_celery=False)
    with patch("app.api.connectors.get_settings", return_value=settings):
        response = client.post(
            "/api/webhooks/github",
            content=body,
            headers={"X-GitHub-Event": "issues", "X-Hub-Signature-256": "sha256=bad"},
        )
    assert response.status_code == 401


def test_github_webhook_valid_signature_accepted(client: TestClient):
    payload = {"action": "opened", "repository": {"full_name": "owner/repo"}}
    body = json.dumps(payload).encode()
    secret = "gh-secret"
    settings = SimpleNamespace(github_webhook_secret=secret, app_env="production", use_celery=False)
    with patch("app.api.connectors.get_settings", return_value=settings):
        response = client.post(
            "/api/webhooks/github",
            content=body,
            headers={"X-GitHub-Event": "issues", "X-Hub-Signature-256": _github_signature(secret, body)},
        )
    assert response.status_code == 200


def test_github_webhook_missing_secret_fails_closed_in_production(client: TestClient):
    payload = {"action": "opened", "repository": {"full_name": "owner/repo"}}
    settings = SimpleNamespace(github_webhook_secret="", app_env="production", use_celery=False)
    with patch("app.api.connectors.get_settings", return_value=settings):
        response = client.post("/api/webhooks/github", json=payload, headers={"X-GitHub-Event": "issues"})
    assert response.status_code == 503


def test_github_webhook_missing_secret_allowed_local(client: TestClient):
    payload = {"action": "opened", "repository": {"full_name": "owner/repo"}}
    settings = SimpleNamespace(github_webhook_secret="", app_env="local", use_celery=False)
    with patch("app.api.connectors.get_settings", return_value=settings):
        response = client.post("/api/webhooks/github", json=payload, headers={"X-GitHub-Event": "issues"})
    assert response.status_code == 200


def test_jira_webhook_signature_required_when_secret_configured(client: TestClient):
    payload = {"webhookEvent": "jira:issue_created", "issue": {"fields": {"project": {"key": "OPS"}}}}
    settings = SimpleNamespace(jira_webhook_secret="jira-secret", app_env="production", use_celery=False)
    with patch("app.api.connectors.get_settings", return_value=settings):
        response = client.post("/api/webhooks/jira", json=payload, headers={"X-Jira-Event": "jira:issue_created"})
    assert response.status_code == 401


def test_jira_webhook_valid_signature_accepted(client: TestClient):
    payload = {"webhookEvent": "jira:issue_created", "issue": {"fields": {"project": {"key": "OPS"}}}}
    body = json.dumps(payload).encode()
    secret = "jira-secret"
    settings = SimpleNamespace(jira_webhook_secret=secret, app_env="production", use_celery=False)
    with patch("app.api.connectors.get_settings", return_value=settings):
        response = client.post(
            "/api/webhooks/jira",
            content=body,
            headers={"X-Jira-Event": "jira:issue_created", "X-Jira-Signature": _jira_signature(secret, body)},
        )
    assert response.status_code == 200

