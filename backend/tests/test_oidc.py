"""TDD: OIDC verification and exchange flow."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from jose import jwt

from app.security.oidc import (
    build_authorize_url,
    create_oidc_exchange_code,
    create_oidc_state,
    parse_id_token_email,
    verify_oidc_id_token_claims,
)


class TestBuildAuthorizeUrl:
    def test_includes_required_params(self):
        url = build_authorize_url(
            issuer="https://login.example.com",
            client_id="cid",
            redirect_uri="http://localhost:8000/cb",
            state="abc",
            nonce="xyz",
            scopes="openid email profile",
        )
        assert "client_id=cid" in url
        assert "state=abc" in url
        assert "nonce=xyz" in url
        assert "response_type=code" in url


class TestOidcIdTokenVerification:
    def test_parse_id_token_email_reads_verified_email(self):
        with patch("app.security.oidc.verify_oidc_id_token_claims") as mock_verify:
            mock_verify.return_value = {"email": "user@corp.com", "sub": "1"}
            assert (
                parse_id_token_email(
                    id_token="fake.jwt.token",
                    issuer="https://login.example.com",
                    audience="client-id",
                    nonce="nonce-1",
                )
                == "user@corp.com"
            )

    def test_missing_email_raises(self):
        with patch("app.security.oidc.verify_oidc_id_token_claims") as mock_verify:
            mock_verify.return_value = {"sub": "1"}
            with pytest.raises(ValueError):
                parse_id_token_email(
                    id_token="fake.jwt.token",
                    issuer="https://login.example.com",
                    audience="client-id",
                    nonce="nonce-1",
                )

    def test_wrong_nonce_raises(self):
        with patch("app.security.oidc.httpx.get") as mock_jwks_get, patch("app.security.oidc.jwt.decode") as mock_decode, patch(
            "app.security.oidc.jwt.get_unverified_header"
        ) as mock_header:
            mock_jwks_get.return_value.json.return_value = {"keys": [{"kid": "k1", "kty": "RSA"}]}
            mock_jwks_get.return_value.raise_for_status.return_value = None
            mock_header.return_value = {"kid": "k1", "alg": "RS256"}
            mock_decode.return_value = {"email": "user@corp.com", "nonce": "different"}

            with pytest.raises(ValueError, match="nonce"):
                verify_oidc_id_token_claims(
                    id_token="token",
                    issuer="https://login.example.com",
                    audience="client-id",
                    nonce="expected",
                )

    def test_forged_or_invalid_signature_raises(self):
        with patch("app.security.oidc.httpx.get") as mock_jwks_get, patch("app.security.oidc.jwt.decode") as mock_decode, patch(
            "app.security.oidc.jwt.get_unverified_header"
        ) as mock_header:
            mock_jwks_get.return_value.json.return_value = {"keys": [{"kid": "k1", "kty": "RSA"}]}
            mock_jwks_get.return_value.raise_for_status.return_value = None
            mock_header.return_value = {"kid": "k1", "alg": "RS256"}
            mock_decode.side_effect = ValueError("invalid signature")

            with pytest.raises(ValueError, match="invalid signature"):
                verify_oidc_id_token_claims(
                    id_token="token",
                    issuer="https://login.example.com",
                    audience="client-id",
                    nonce="expected",
                )

    def test_wrong_issuer_or_audience_rejected(self):
        with patch("app.security.oidc.httpx.get") as mock_jwks_get, patch("app.security.oidc.jwt.decode") as mock_decode, patch(
            "app.security.oidc.jwt.get_unverified_header"
        ) as mock_header:
            mock_jwks_get.return_value.json.return_value = {"keys": [{"kid": "k1", "kty": "RSA"}]}
            mock_jwks_get.return_value.raise_for_status.return_value = None
            mock_header.return_value = {"kid": "k1", "alg": "RS256"}
            mock_decode.side_effect = ValueError("audience mismatch")

            with pytest.raises(ValueError, match="audience mismatch"):
                verify_oidc_id_token_claims(
                    id_token="token",
                    issuer="https://login.example.com",
                    audience="client-id",
                    nonce="expected",
                )


class TestOidcCallbackFlow:
    def test_callback_redirects_with_code_not_token(self, client: TestClient, test_tenant):
        state = create_oidc_state(nonce="nonce-1")
        tokens = {"id_token": "signed-id-token"}
        with patch("app.api.auth.get_settings") as mock_settings, patch("app.api.auth.fetch_oidc_token") as mock_fetch, patch(
            "app.api.auth.parse_id_token_email"
        ) as mock_parse:
            mock_settings.return_value.oidc_issuer = "https://login.example.com"
            mock_settings.return_value.oidc_client_id = "client-id"
            mock_settings.return_value.oidc_client_secret = "secret"
            mock_settings.return_value.oidc_redirect_uri = "http://localhost:8000/api/auth/oidc/callback"
            mock_settings.return_value.oidc_default_tenant_id = test_tenant.id
            mock_settings.return_value.frontend_base_url = "http://localhost:3000"
            mock_settings.return_value.jwt_secret_key = "test_secret_key_for_testing"
            mock_settings.return_value.jwt_algorithm = "HS256"
            mock_fetch.return_value = tokens
            mock_parse.return_value = "oidc.user@example.com"

            response = client.get(
                f"/api/auth/oidc/callback?code=abc&state={state}",
                follow_redirects=False,
            )

        assert response.status_code == 307
        assert "code=" in response.headers["location"]
        assert "token=" not in response.headers["location"]

    def test_exchange_rejects_forged_or_expired_code(self, client: TestClient):
        forged = "bad.code.token"
        response = client.post("/api/auth/oidc/exchange", json={"code": forged})
        assert response.status_code == 400

        expired = create_oidc_exchange_code(
            user_id=12,
            email="a@b.com",
            tenant_ids=[1, 2],
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
        )
        expired_response = client.post("/api/auth/oidc/exchange", json={"code": expired})
        assert expired_response.status_code == 400

    def test_exchange_returns_access_token_for_valid_code(self, client: TestClient):
        code = create_oidc_exchange_code(user_id=12, email="a@b.com", tenant_ids=[1, 2])
        response = client.post("/api/auth/oidc/exchange", json={"code": code})
        assert response.status_code == 200
        payload = response.json()
        assert "access_token" in payload
        claims = jwt.get_unverified_claims(payload["access_token"])
        assert claims["sub"] == "a@b.com"
