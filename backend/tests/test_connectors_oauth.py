"""Tests for connector OAuth flow."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


class TestOAuthAuthorize:
    def test_github_authorize_returns_url(self, client: TestClient):
        with patch("app.api.connectors.get_settings") as mock_settings:
            mock_settings.return_value.github_client_id = "test-client-id"
            mock_settings.return_value.github_client_secret = "x"
            mock_settings.return_value.connector_oauth_redirect_uri = "http://localhost:8000/api/connectors/oauth/callback"
            mock_settings.return_value.frontend_base_url = "http://localhost:3000"

            response = client.get(
                "/api/connectors/oauth/github/authorize?tenant_id=1&project_id=2"
            )
            assert response.status_code == 200
            data = response.json()
            assert "authorize_url" in data
            assert "github.com" in data["authorize_url"]
            assert "client_id=test-client-id" in data["authorize_url"]
            assert "state=" in data["authorize_url"]

    def test_github_authorize_not_configured_returns_500(self, client: TestClient):
        with patch("app.api.connectors.get_settings") as mock_settings:
            mock_settings.return_value.github_client_id = ""
            mock_settings.return_value.github_client_secret = ""

            response = client.get(
                "/api/connectors/oauth/github/authorize?tenant_id=1"
            )
            assert response.status_code == 500

    def test_slack_authorize_returns_url(self, client: TestClient):
        with patch("app.api.connectors.get_settings") as mock_settings:
            mock_settings.return_value.slack_client_id = "slack-id"
            mock_settings.return_value.slack_client_secret = "x"
            mock_settings.return_value.connector_oauth_redirect_uri = "http://localhost:8000/api/connectors/oauth/callback"

            response = client.get(
                "/api/connectors/oauth/slack/authorize?tenant_id=1"
            )
            assert response.status_code == 200
            data = response.json()
            assert "slack.com" in data["authorize_url"]


class TestOAuthCallback:
    def test_callback_invalid_state_returns_400(self, client: TestClient):
        response = client.get(
            "/api/connectors/oauth/callback?code=abc&state=invalid-json"
        )
        assert response.status_code == 400

    def test_callback_missing_tenant_id_returns_400(self, client: TestClient):
        import json
        state = json.dumps({"connector_id": "github", "project_id": None})
        response = client.get(
            f"/api/connectors/oauth/callback?code=abc&state={state}"
        )
        assert response.status_code == 400
