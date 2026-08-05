"""Tests for connector OAuth flow."""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from jose import jwt

from app.security.oidc import create_connector_oauth_state


class TestOAuthAuthorize:
    def test_github_authorize_requires_auth(self, client: TestClient):
        response = client.get("/api/connectors/oauth/github/authorize?tenant_id=1&project_id=2")
        assert response.status_code == 401

    def test_github_authorize_returns_url(self, client: TestClient, auth_headers: dict, test_tenant):
        with patch("app.api.connectors.get_settings") as mock_settings:
            mock_settings.return_value.github_client_id = "test-client-id"
            mock_settings.return_value.github_client_secret = "x"
            mock_settings.return_value.connector_oauth_redirect_uri = "http://localhost:8000/api/connectors/oauth/callback"
            mock_settings.return_value.frontend_base_url = "http://localhost:3000"
            mock_settings.return_value.jwt_secret_key = "test_secret_key_for_testing"
            mock_settings.return_value.jwt_algorithm = "HS256"

            response = client.get(
                f"/api/connectors/oauth/github/authorize?tenant_id={test_tenant.id}&project_id=2",
                headers=auth_headers,
            )
            assert response.status_code == 200
            data = response.json()
            assert "authorize_url" in data
            assert "github.com" in data["authorize_url"]
            assert "client_id=test-client-id" in data["authorize_url"]
            parsed = urlparse(data["authorize_url"])
            query = parse_qs(parsed.query)
            assert "state" in query
            state = query["state"][0]
            claims = jwt.decode(state, "test_secret_key_for_testing", algorithms=["HS256"])
            assert claims["purpose"] == "connector_oauth"
            assert claims["tenant_id"] == test_tenant.id
            assert claims["connector_id"] == "github"
            assert claims["project_id"] == 2

    def test_github_authorize_not_configured_returns_500(self, client: TestClient, auth_headers: dict, test_tenant):
        with patch("app.api.connectors.get_settings") as mock_settings:
            mock_settings.return_value.github_client_id = ""
            mock_settings.return_value.github_client_secret = ""

            response = client.get(
                f"/api/connectors/oauth/github/authorize?tenant_id={test_tenant.id}",
                headers=auth_headers,
            )
            assert response.status_code == 500

    def test_slack_authorize_returns_url(self, client: TestClient, auth_headers: dict, test_tenant):
        with patch("app.api.connectors.get_settings") as mock_settings:
            mock_settings.return_value.slack_client_id = "slack-id"
            mock_settings.return_value.slack_client_secret = "x"
            mock_settings.return_value.connector_oauth_redirect_uri = "http://localhost:8000/api/connectors/oauth/callback"

            response = client.get(
                f"/api/connectors/oauth/slack/authorize?tenant_id={test_tenant.id}",
                headers=auth_headers,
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

    def test_callback_expired_state_returns_400(self, client: TestClient):
        state = create_connector_oauth_state(
            connector_id="github",
            tenant_id=1,
            user_id=1,
            project_id=None,
            expires_at=datetime.now(UTC) - timedelta(minutes=1),
        )
        response = client.get(f"/api/connectors/oauth/callback?code=abc&state={state}")
        assert response.status_code == 400

    def test_callback_foreign_tenant_state_returns_403(
        self, client: TestClient, test_user, other_tenant
    ):
        state = create_connector_oauth_state(
            connector_id="github",
            tenant_id=other_tenant.id,
            user_id=test_user.id,
            project_id=None,
        )
        response = client.get(f"/api/connectors/oauth/callback?code=abc&state={state}")
        assert response.status_code == 403

    def test_callback_valid_state_redirects(self, client: TestClient, test_tenant, test_user):
        state = create_connector_oauth_state(
            connector_id="github",
            tenant_id=test_tenant.id,
            user_id=test_user.id,
            project_id=None,
        )
        fake_token_response = MagicMock(status_code=200)
        fake_token_response.json.return_value = {"access_token": "gh-token", "token_type": "bearer"}

        async_post = AsyncMock(return_value=fake_token_response)
        async_client = MagicMock()
        async_client.__aenter__.return_value = async_client
        async_client.__aexit__.return_value = AsyncMock(return_value=False)
        async_client.post = async_post

        with patch("app.api.connectors.httpx.AsyncClient", return_value=async_client), patch(
            "app.api.connectors._fetch_display_name_and_default_config",
            AsyncMock(return_value=("GitHub User", {"repos": []})),
        ):
            response = client.get(
                f"/api/connectors/oauth/callback?code=abc&state={state}",
                follow_redirects=False,
            )

        assert response.status_code == 302
        assert "connected=github" in response.headers["location"]
        assert "instance_id=" in response.headers["location"]
        async_post.assert_awaited_once()

    def test_callback_rejects_tampered_state(self, client: TestClient, test_tenant, test_user):
        state = create_connector_oauth_state(
            connector_id="github",
            tenant_id=test_tenant.id,
            user_id=test_user.id,
            project_id=None,
        )
        tampered_state = f"{state}tampered"
        response = client.get(f"/api/connectors/oauth/callback?code=abc&state={tampered_state}")
        assert response.status_code == 400
