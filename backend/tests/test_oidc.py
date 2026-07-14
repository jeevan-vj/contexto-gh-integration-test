"""TDD: OIDC helpers (P5)."""

from unittest.mock import MagicMock, patch

import pytest

from app.security.oidc import build_authorize_url, parse_id_token_email


class TestBuildAuthorizeUrl:
    def test_includes_required_params(self):
        url = build_authorize_url(
            issuer="https://login.example.com",
            client_id="cid",
            redirect_uri="http://localhost:8000/cb",
            state="abc",
            scopes="openid email profile",
        )
        assert "client_id=cid" in url
        assert "state=abc" in url
        assert "response_type=code" in url


class TestParseIdTokenEmail:
    def test_reads_email_claim(self):
        with patch("app.security.oidc.jwt.get_unverified_claims") as mock_claims:
            mock_claims.return_value = {"email": "user@corp.com", "sub": "1"}
            assert parse_id_token_email("fake.jwt.token") == "user@corp.com"

    def test_missing_email_raises(self):
        with patch("app.security.oidc.jwt.get_unverified_claims") as mock_claims:
            mock_claims.return_value = {"sub": "1"}
            with pytest.raises(ValueError):
                parse_id_token_email("fake.jwt.token")
