"""TDD: MCP API key auth scoped to tenant (J5)."""

from unittest.mock import MagicMock, patch

import pytest

from app.mcp.auth import verify_mcp_tenant_access
from app.models.db import ApiKey


class TestMcpAuth:
    @patch("app.mcp.auth.get_settings")
    def test_skips_when_auth_disabled(self, mock_settings):
        mock_settings.return_value = MagicMock(mcp_require_api_key=False)
        assert verify_mcp_tenant_access(tenant_id=1) is None

    @patch("app.mcp.auth.lookup_api_key")
    @patch("app.mcp.auth.SessionLocal")
    @patch("app.mcp.auth.get_settings")
    def test_rejects_missing_env_key(self, mock_settings, mock_session_local, mock_lookup):
        mock_settings.return_value = MagicMock(mcp_require_api_key=True)
        with patch.dict("os.environ", {}, clear=True):
            err = verify_mcp_tenant_access(tenant_id=1)
        assert err is not None
        assert "CONTEXTO_API_KEY" in err
        mock_lookup.assert_not_called()

    @patch("app.mcp.auth.lookup_api_key")
    @patch("app.mcp.auth.SessionLocal")
    @patch("app.mcp.auth.get_settings")
    def test_rejects_wrong_tenant(self, mock_settings, mock_session_local, mock_lookup):
        mock_settings.return_value = MagicMock(mcp_require_api_key=True)
        db = MagicMock()
        mock_session_local.return_value = db
        mock_lookup.return_value = ApiKey(tenant_id=99, key_hash="x", key_prefix="ctxo_…", user_id=1)

        with patch.dict("os.environ", {"CONTEXTO_API_KEY": "ctxo_testkey123456789012345678901234"}):
            err = verify_mcp_tenant_access(tenant_id=1)
        assert err is not None
        assert "not authorized" in err.lower()
        db.close.assert_called_once()

    @patch("app.mcp.auth.lookup_api_key")
    @patch("app.mcp.auth.SessionLocal")
    @patch("app.mcp.auth.get_settings")
    def test_accepts_matching_tenant(self, mock_settings, mock_session_local, mock_lookup):
        mock_settings.return_value = MagicMock(mcp_require_api_key=True)
        db = MagicMock()
        mock_session_local.return_value = db
        mock_lookup.return_value = ApiKey(tenant_id=1, key_hash="x", key_prefix="ctxo_…", user_id=1)

        with patch.dict("os.environ", {"CONTEXTO_API_KEY": "ctxo_testkey123456789012345678901234"}):
            assert verify_mcp_tenant_access(tenant_id=1) is None
