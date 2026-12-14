"""TDD: MCP API key auth scoped to tenant (J5) + ingest RBAC (MCP-INGEST-1)."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.mcp.auth import authorize_mcp, verify_mcp_tenant_access
from app.mcp.keys import load_tenant_api_keys
from app.models.db import ApiKey, Project, Tenant, User, user_tenants
from app.security.api_keys import generate_api_key
from app.security.auth import hash_password
from app.security.rbac import ROLE_CURATOR, ROLE_MEMBER


def _set_role(db: Session, user: User, tenant: Tenant, role: str) -> None:
    db.execute(
        update(user_tenants)
        .where(user_tenants.c.user_id == user.id, user_tenants.c.tenant_id == tenant.id)
        .values(role=role)
    )
    db.commit()


def _no_close_session(session: Session) -> MagicMock:
    """Wrap a real session so auth helpers can close without killing the fixture."""
    wrapper = MagicMock()
    wrapper.__enter__ = MagicMock(return_value=session)

    def _close() -> None:
        return None

    # Delegate ORM ops to the real session while ignoring close().
    wrapper.add = session.add
    wrapper.commit = session.commit
    wrapper.refresh = session.refresh
    wrapper.execute = session.execute
    wrapper.scalar = session.scalar
    wrapper.scalars = session.scalars
    wrapper.query = session.query
    wrapper.get = session.get
    wrapper.close = _close
    return wrapper


def _make_key(db: Session, *, tenant: Tenant, user: User, project_id: int | None = None) -> str:
    full_key, key_hash, key_prefix = generate_api_key()
    db.add(
        ApiKey(
            tenant_id=tenant.id,
            project_id=project_id,
            user_id=user.id,
            name="mcp",
            key_hash=key_hash,
            key_prefix=key_prefix,
            is_active=True,
        )
    )
    db.commit()
    return full_key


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


class TestAuthorizeMcp:
    def test_ingest_requires_api_key_even_when_read_auth_disabled(
        self,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
    ):
        with patch("app.mcp.auth.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(mcp_require_api_key=False)
            with patch.dict("os.environ", {}, clear=True):
                result = authorize_mcp(
                    tenant_id=test_tenant.id,
                    project_id=test_project.id,
                    require_ingest=True,
                )
        assert isinstance(result, str)
        assert "CONTEXTO_API_KEY" in result

    def test_ingest_rejects_member(
        self,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
    ):
        user = User(email="member-auth@example.com", hashed_password=hash_password("x"))
        user.tenants.append(test_tenant)
        db_session.add(user)
        db_session.flush()
        _set_role(db_session, user, test_tenant, ROLE_MEMBER)
        key = _make_key(db_session, tenant=test_tenant, user=user)

        with patch("app.mcp.auth.SessionLocal", return_value=_no_close_session(db_session)):
            with patch.dict("os.environ", {"CONTEXTO_API_KEY": key}):
                result = authorize_mcp(
                    tenant_id=test_tenant.id,
                    project_id=test_project.id,
                    require_ingest=True,
                )
        assert isinstance(result, str)
        assert "curator" in result.lower() or "role" in result.lower()

    def test_ingest_accepts_curator_and_binds_project_scope(
        self,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
    ):
        user = User(email="curator-auth@example.com", hashed_password=hash_password("x"))
        user.tenants.append(test_tenant)
        db_session.add(user)
        db_session.flush()
        _set_role(db_session, user, test_tenant, ROLE_CURATOR)
        key = _make_key(db_session, tenant=test_tenant, user=user, project_id=test_project.id)

        with patch("app.mcp.auth.SessionLocal", return_value=_no_close_session(db_session)):
            with patch.dict("os.environ", {"CONTEXTO_API_KEY": key}):
                result = authorize_mcp(
                    tenant_id=test_tenant.id,
                    project_id=None,
                    require_ingest=True,
                )
        assert not isinstance(result, str)
        assert result.tenant_id == test_tenant.id
        assert result.project_id == test_project.id
        assert result.user_id == user.id

    def test_project_scoped_key_rejects_other_project(
        self,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
    ):
        sibling = Project(name="Sibling Auth", tenant_id=test_tenant.id)
        db_session.add(sibling)
        db_session.commit()
        db_session.refresh(sibling)

        user = User(email="scoped@example.com", hashed_password=hash_password("x"))
        user.tenants.append(test_tenant)
        db_session.add(user)
        db_session.flush()
        _set_role(db_session, user, test_tenant, ROLE_CURATOR)
        key = _make_key(db_session, tenant=test_tenant, user=user, project_id=test_project.id)

        with patch("app.mcp.auth.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(mcp_require_api_key=True)
            with patch("app.mcp.auth.SessionLocal", return_value=_no_close_session(db_session)):
                with patch.dict("os.environ", {"CONTEXTO_API_KEY": key}):
                    result = authorize_mcp(
                        tenant_id=test_tenant.id,
                        project_id=sibling.id,
                        require_ingest=False,
                    )
        assert isinstance(result, str)
        assert "project" in result.lower()


class TestTenantKeyFile:
    def test_load_tenant_api_keys_skips_comments_and_blank_lines(self, tmp_path: Path):
        key_file = tmp_path / "mcp.keys"
        key_file.write_text(
            "\n# comment\n1=ctxo_one\n\nnot-a-pair\n2 = ctxo_two \n",
            encoding="utf-8",
        )
        assert load_tenant_api_keys(key_file) == {1: "ctxo_one", 2: "ctxo_two"}

    def test_missing_key_file_is_empty(self, tmp_path: Path):
        assert load_tenant_api_keys(tmp_path / "missing.keys") == {}

    def test_ingest_uses_key_file_for_requested_tenant(
        self,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
        tmp_path: Path,
    ):
        user = User(email="file-key@example.com", hashed_password=hash_password("x"))
        user.tenants.append(test_tenant)
        db_session.add(user)
        db_session.flush()
        _set_role(db_session, user, test_tenant, ROLE_CURATOR)
        key = _make_key(db_session, tenant=test_tenant, user=user)
        key_file = tmp_path / "mcp.keys"
        key_file.write_text(f"{test_tenant.id}={key}\n", encoding="utf-8")

        env = {"CONTEXTO_API_KEYS_FILE": str(key_file)}
        with patch("app.mcp.auth.SessionLocal", return_value=_no_close_session(db_session)):
            with patch.dict("os.environ", env, clear=True):
                result = authorize_mcp(
                    tenant_id=test_tenant.id,
                    project_id=test_project.id,
                    require_ingest=True,
                )
        assert not isinstance(result, str)
        assert result.tenant_id == test_tenant.id
        assert result.project_id == test_project.id
        assert result.user_id == user.id

    def test_key_file_wins_over_single_key_for_other_tenant(
        self,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
        tmp_path: Path,
    ):
        other = Tenant(name="Other MCP Tenant")
        db_session.add(other)
        db_session.commit()
        db_session.refresh(other)

        user = User(email="file-wins@example.com", hashed_password=hash_password("x"))
        user.tenants.append(test_tenant)
        user.tenants.append(other)
        db_session.add(user)
        db_session.flush()
        _set_role(db_session, user, test_tenant, ROLE_CURATOR)
        _set_role(db_session, user, other, ROLE_CURATOR)
        file_key = _make_key(db_session, tenant=test_tenant, user=user)
        other_key = _make_key(db_session, tenant=other, user=user)
        key_file = tmp_path / "mcp.keys"
        key_file.write_text(f"{test_tenant.id}={file_key}\n", encoding="utf-8")

        env = {
            "CONTEXTO_API_KEYS_FILE": str(key_file),
            "CONTEXTO_API_KEY": other_key,
        }
        with patch("app.mcp.auth.SessionLocal", return_value=_no_close_session(db_session)):
            with patch.dict("os.environ", env, clear=True):
                result = authorize_mcp(
                    tenant_id=test_tenant.id,
                    project_id=test_project.id,
                    require_ingest=True,
                )
        assert not isinstance(result, str)
        assert result.tenant_id == test_tenant.id

    def test_missing_tenant_in_key_file_names_the_tenant(
        self,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
        tmp_path: Path,
    ):
        key_file = tmp_path / "mcp.keys"
        key_file.write_text("999=ctxo_someoneelse\n", encoding="utf-8")
        env = {"CONTEXTO_API_KEYS_FILE": str(key_file)}
        with patch.dict("os.environ", env, clear=True):
            result = authorize_mcp(
                tenant_id=test_tenant.id,
                project_id=test_project.id,
                require_ingest=True,
            )
        assert isinstance(result, str)
        assert str(test_tenant.id) in result
        assert "CONTEXTO_API_KEYS_FILE" in result
