"""TDD: MCP ingest_text tool (MCP-INGEST-1)."""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ingestion.text import ingest_text_content
from app.ingestion.text_job import run_text_ingest_job
from app.mcp_server import ingest_text
from app.models.db import ApiKey, IngestionJob, Project, Tenant, User, user_tenants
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
    wrapper = MagicMock()
    wrapper.add = session.add
    wrapper.commit = session.commit
    wrapper.refresh = session.refresh
    wrapper.execute = session.execute
    wrapper.scalar = session.scalar
    wrapper.scalars = session.scalars
    wrapper.get = session.get
    wrapper.flush = session.flush
    wrapper.rollback = session.rollback
    wrapper.close = MagicMock()
    return wrapper


def _make_api_key(
    db: Session,
    *,
    tenant: Tenant,
    user: User,
    project_id: int | None = None,
    is_active: bool = True,
) -> str:
    full_key, key_hash, key_prefix = generate_api_key()
    db.add(
        ApiKey(
            tenant_id=tenant.id,
            project_id=project_id,
            user_id=user.id,
            name="mcp-ingest",
            key_hash=key_hash,
            key_prefix=key_prefix,
            is_active=is_active,
        )
    )
    db.commit()
    return full_key


@pytest.fixture
def curator_user(db_session: Session, test_tenant: Tenant) -> User:
    user = User(email="curator@example.com", hashed_password=hash_password("password123"))
    user.tenants.append(test_tenant)
    db_session.add(user)
    db_session.flush()
    _set_role(db_session, user, test_tenant, ROLE_CURATOR)
    db_session.refresh(user)
    return user


@pytest.fixture
def member_user(db_session: Session, test_tenant: Tenant) -> User:
    user = User(email="member@example.com", hashed_password=hash_password("password123"))
    user.tenants.append(test_tenant)
    db_session.add(user)
    db_session.flush()
    _set_role(db_session, user, test_tenant, ROLE_MEMBER)
    db_session.refresh(user)
    return user


@pytest.fixture
def other_project(db_session: Session, other_tenant: Tenant) -> Project:
    project = Project(name="Other Project", tenant_id=other_tenant.id)
    db_session.add(project)
    db_session.commit()
    db_session.refresh(project)
    return project


class TestIngestTextTool:
    @pytest.mark.asyncio
    @patch("app.mcp_server.run_text_ingest_job")
    @patch("app.mcp_server.SessionLocal")
    async def test_successful_markdown_ingestion(
        self,
        mock_session_local,
        mock_run_job,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
        curator_user: User,
    ):
        key = _make_api_key(db_session, tenant=test_tenant, user=curator_user)
        job = IngestionJob(
            id=42,
            tenant_id=test_tenant.id,
            project_id=test_project.id,
            source_type="document",
            source_name="runbook.md",
            status="completed",
        )
        mock_run_job.return_value = (job, 3)
        wrapped = _no_close_session(db_session)
        mock_session_local.return_value = wrapped

        with patch("app.mcp.auth.SessionLocal", return_value=wrapped):
            with patch.dict("os.environ", {"CONTEXTO_API_KEY": key}):
                result = await ingest_text(
                    tenant_id=test_tenant.id,
                    project_id=test_project.id,
                    source_name="runbook.md",
                    content="# Outage\n\nRestart the payment gateway.",
                )

        assert "Error" not in result
        assert "42" in result
        assert "completed" in result
        assert "runbook.md" in result
        assert "3" in result
        mock_run_job.assert_called_once()

    @pytest.mark.asyncio
    async def test_empty_content_returns_error(self):
        result = await ingest_text(
            tenant_id=1,
            project_id=1,
            source_name="empty.md",
            content="   ",
        )
        assert result.startswith("Error:")
        assert "empty" in result.lower()

    @pytest.mark.asyncio
    async def test_empty_source_name_returns_error(self):
        result = await ingest_text(
            tenant_id=1,
            project_id=1,
            source_name="  ",
            content="# hello",
        )
        assert result.startswith("Error:")
        assert "source_name" in result.lower()

    @pytest.mark.asyncio
    @patch("app.mcp_server.get_settings")
    async def test_oversized_content_returns_error(self, mock_settings):
        mock_settings.return_value = MagicMock(mcp_max_text_chars=10)
        result = await ingest_text(
            tenant_id=1,
            project_id=1,
            source_name="big.md",
            content="x" * 11,
        )
        assert result.startswith("Error:")
        assert "too large" in result.lower() or "max" in result.lower()

    @pytest.mark.asyncio
    async def test_missing_api_key_denied_even_when_read_auth_disabled(
        self,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
    ):
        wrapped = _no_close_session(db_session)
        with patch("app.mcp.auth.SessionLocal", return_value=wrapped):
            with patch.dict("os.environ", {}, clear=False):
                os.environ.pop("CONTEXTO_API_KEY", None)
                result = await ingest_text(
                    tenant_id=test_tenant.id,
                    project_id=test_project.id,
                    source_name="note.md",
                    content="# note",
                )
        assert result.startswith("Error:")
        assert "CONTEXTO_API_KEY" in result

    @pytest.mark.asyncio
    async def test_invalid_api_key_denied(
        self,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
    ):
        wrapped = _no_close_session(db_session)
        with patch("app.mcp.auth.SessionLocal", return_value=wrapped):
            with patch.dict("os.environ", {"CONTEXTO_API_KEY": "ctxo_notarealkey012345678901234567890"}):
                result = await ingest_text(
                    tenant_id=test_tenant.id,
                    project_id=test_project.id,
                    source_name="note.md",
                    content="# note",
                )
        assert result.startswith("Error:")
        assert "invalid" in result.lower()

    @pytest.mark.asyncio
    async def test_revoked_api_key_denied(
        self,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
        curator_user: User,
    ):
        key = _make_api_key(
            db_session,
            tenant=test_tenant,
            user=curator_user,
            is_active=False,
        )
        wrapped = _no_close_session(db_session)
        with patch("app.mcp.auth.SessionLocal", return_value=wrapped):
            with patch.dict("os.environ", {"CONTEXTO_API_KEY": key}):
                result = await ingest_text(
                    tenant_id=test_tenant.id,
                    project_id=test_project.id,
                    source_name="note.md",
                    content="# note",
                )
        assert result.startswith("Error:")
        assert "invalid" in result.lower()

    @pytest.mark.asyncio
    async def test_member_role_denied(
        self,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
        member_user: User,
    ):
        key = _make_api_key(db_session, tenant=test_tenant, user=member_user)
        wrapped = _no_close_session(db_session)
        with patch("app.mcp.auth.SessionLocal", return_value=wrapped):
            with patch.dict("os.environ", {"CONTEXTO_API_KEY": key}):
                result = await ingest_text(
                    tenant_id=test_tenant.id,
                    project_id=test_project.id,
                    source_name="note.md",
                    content="# note",
                )
        assert result.startswith("Error:")
        assert "curator" in result.lower() or "role" in result.lower()

    @pytest.mark.asyncio
    @patch("app.mcp_server.run_text_ingest_job")
    @patch("app.mcp_server.SessionLocal")
    async def test_admin_role_allowed(
        self,
        mock_session_local,
        mock_run_job,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
        test_user: User,
    ):
        assert test_user.tenants[0].id == test_tenant.id
        key = _make_api_key(db_session, tenant=test_tenant, user=test_user)
        job = IngestionJob(
            id=7,
            tenant_id=test_tenant.id,
            project_id=test_project.id,
            source_type="document",
            source_name="admin.md",
            status="completed",
        )
        mock_run_job.return_value = (job, 1)
        wrapped = _no_close_session(db_session)
        mock_session_local.return_value = wrapped

        with patch("app.mcp.auth.SessionLocal", return_value=wrapped):
            with patch.dict("os.environ", {"CONTEXTO_API_KEY": key}):
                result = await ingest_text(
                    tenant_id=test_tenant.id,
                    project_id=test_project.id,
                    source_name="admin.md",
                    content="# admin note",
                )
        assert "Error" not in result
        assert "completed" in result

    @pytest.mark.asyncio
    async def test_project_scoped_key_rejects_other_project(
        self,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
        curator_user: User,
    ):
        other = Project(name="Sibling", tenant_id=test_tenant.id)
        db_session.add(other)
        db_session.commit()
        db_session.refresh(other)

        key = _make_api_key(
            db_session,
            tenant=test_tenant,
            user=curator_user,
            project_id=test_project.id,
        )
        wrapped = _no_close_session(db_session)
        with patch("app.mcp.auth.SessionLocal", return_value=wrapped):
            with patch.dict("os.environ", {"CONTEXTO_API_KEY": key}):
                result = await ingest_text(
                    tenant_id=test_tenant.id,
                    project_id=other.id,
                    source_name="leak.md",
                    content="# should fail",
                )
        assert result.startswith("Error:")
        assert "project" in result.lower()

    @pytest.mark.asyncio
    async def test_cross_tenant_project_rejected(
        self,
        db_session: Session,
        test_tenant: Tenant,
        other_project: Project,
        curator_user: User,
    ):
        key = _make_api_key(db_session, tenant=test_tenant, user=curator_user)
        wrapped = _no_close_session(db_session)
        with patch("app.mcp.auth.SessionLocal", return_value=wrapped):
            with patch.dict("os.environ", {"CONTEXTO_API_KEY": key}):
                with patch("app.mcp_server.SessionLocal", return_value=wrapped):
                    result = await ingest_text(
                        tenant_id=test_tenant.id,
                        project_id=other_project.id,
                        source_name="cross.md",
                        content="# cross tenant",
                    )
        assert result.startswith("Error:")

    @pytest.mark.asyncio
    async def test_missing_project_rejected(
        self,
        db_session: Session,
        test_tenant: Tenant,
        curator_user: User,
    ):
        key = _make_api_key(db_session, tenant=test_tenant, user=curator_user)
        wrapped = _no_close_session(db_session)
        with patch("app.mcp.auth.SessionLocal", return_value=wrapped):
            with patch.dict("os.environ", {"CONTEXTO_API_KEY": key}):
                with patch("app.mcp_server.SessionLocal", return_value=wrapped):
                    result = await ingest_text(
                        tenant_id=test_tenant.id,
                        project_id=99999,
                        source_name="missing.md",
                        content="# missing project",
                    )
        assert result.startswith("Error:")
        assert "project" in result.lower()

    @patch("app.ingestion.text_job.ingest_text_content")
    def test_job_marked_failed_when_upsert_raises(
        self,
        mock_ingest,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
    ):
        mock_ingest.side_effect = RuntimeError("embed failed")
        with pytest.raises(RuntimeError, match="embed failed"):
            run_text_ingest_job(
                db_session,
                tenant_id=test_tenant.id,
                project_id=test_project.id,
                source_name="fail.md",
                content="# boom",
            )
        job = db_session.scalars(select(IngestionJob).order_by(IngestionJob.id.desc())).first()
        assert job is not None
        assert job.status == "failed"
        assert job.source_name == "fail.md"

    @patch("app.ingestion.text_job.ingest_text_content", return_value=2)
    def test_job_marked_completed_on_success(
        self,
        _mock_ingest,
        db_session: Session,
        test_tenant: Tenant,
        test_project: Project,
    ):
        job, chunk_count = run_text_ingest_job(
            db_session,
            tenant_id=test_tenant.id,
            project_id=test_project.id,
            source_name="ok.md",
            content="# ok",
        )
        assert chunk_count == 2
        assert job.status == "completed"
        assert job.source_type == "document"
        assert job.source_name == "ok.md"


class TestTextIngestHelper:
    @patch("app.ingestion.text.upsert_chunks", return_value=4)
    @patch("app.ingestion.text.chunk_text", return_value=["a", "b", "c", "d"])
    def test_ingest_text_content_upserts_chunks(self, mock_chunk, mock_upsert):
        count = ingest_text_content(
            tenant_id=1,
            project_id=2,
            source_name="note.md",
            text="# hello",
            source_url="mcp://note.md",
        )
        assert count == 4
        mock_chunk.assert_called_once_with("# hello")
        mock_upsert.assert_called_once()
        kwargs = mock_upsert.call_args.kwargs
        assert kwargs["tenant_id"] == 1
        assert kwargs["project_id"] == 2
        assert kwargs["source_type"] == "document"
        assert kwargs["source_name"] == "note.md"
        assert len(kwargs["chunks"]) == 4

    def test_ingest_text_content_empty_returns_zero(self):
        assert ingest_text_content(
            tenant_id=1,
            project_id=2,
            source_name="note.md",
            text="  \n",
        ) == 0
