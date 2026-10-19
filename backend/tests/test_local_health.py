"""TDD: local health self-test endpoint."""

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.db import ApiKey
from app.models.db import IngestionJob, Project, ReindexJob
from app.security.api_keys import generate_api_key
from app.vectordb.collections import _EMBEDDING_MODEL_FIELD


class TestLocalHealthEndpoint:
    @patch("app.api.local_health.probe_embedding_health")
    @patch("app.api.local_health.probe_chat_health")
    @patch("app.api.local_health.get_qdrant_client")
    def test_local_health_api_key_matching_tenant_ok(
        self,
        mock_qdrant,
        mock_chat,
        mock_embedding,
        client: TestClient,
        db_session: Session,
        test_user,
        test_tenant,
    ):
        mock_chat.return_value = {"provider": "openai", "model": "gpt-4o-mini", "ok": True}
        mock_embedding.return_value = {"provider": "openai", "model": "text-embedding-3-small", "ok": True}
        qdrant_client = MagicMock()
        qdrant_client.get_collection.return_value = MagicMock()
        qdrant_client.scroll.return_value = ([], None)
        mock_qdrant.return_value = qdrant_client

        full_key, key_hash, key_prefix = generate_api_key()
        db_session.add(
            ApiKey(
                tenant_id=test_tenant.id,
                user_id=test_user.id,
                name="health-api-key",
                key_hash=key_hash,
                key_prefix=key_prefix,
            )
        )
        db_session.commit()

        response = client.get(
            "/api/local/health",
            headers={"Authorization": f"Bearer {full_key}"},
        )
        assert response.status_code == 200
        assert response.json()["tenant_id"] == test_tenant.id

    def test_local_health_api_key_other_tenant_forbidden(
        self,
        client: TestClient,
        db_session: Session,
        test_user,
        test_tenant,
        other_tenant,
    ):
        full_key, key_hash, key_prefix = generate_api_key()
        db_session.add(
            ApiKey(
                tenant_id=test_tenant.id,
                user_id=test_user.id,
                name="health-api-key",
                key_hash=key_hash,
                key_prefix=key_prefix,
            )
        )
        db_session.commit()

        response = client.get(
            f"/api/local/health?tenant_id={other_tenant.id}",
            headers={"Authorization": f"Bearer {full_key}"},
        )
        assert response.status_code == 403

    def test_local_health_requires_auth(self, client: TestClient):
        response = client.get("/api/local/health?tenant_id=1")
        assert response.status_code == 401

    def test_local_health_forbidden_other_tenant(
        self, client: TestClient, auth_headers: dict, other_tenant
    ):
        response = client.get(f"/api/local/health?tenant_id={other_tenant.id}", headers=auth_headers)
        assert response.status_code == 403

    @patch("app.api.local_health.probe_embedding_health")
    @patch("app.api.local_health.probe_chat_health")
    @patch("app.api.local_health.get_qdrant_client")
    def test_local_health_returns_warn_without_chunks(
        self,
        mock_qdrant,
        mock_chat,
        mock_embedding,
        client: TestClient,
        auth_headers: dict,
        test_tenant,
    ):
        mock_chat.return_value = {"provider": "openai", "model": "gpt-4o-mini", "ok": True}
        mock_embedding.return_value = {
            "provider": "openai",
            "model": "text-embedding-3-small",
            "ok": True,
            "dimension": 1536,
        }
        qdrant_client = MagicMock()
        qdrant_client.get_collection.return_value = MagicMock()
        qdrant_client.scroll.return_value = ([], None)
        mock_qdrant.return_value = qdrant_client

        response = client.get(f"/api/local/health?tenant_id={test_tenant.id}", headers=auth_headers)
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "warn"
        check_ids = {check["id"] for check in payload["checks"]}
        assert "indexed_chunks" in check_ids
        assert "context_graph" in check_ids

    @patch("app.api.local_health.probe_embedding_health")
    @patch("app.api.local_health.probe_chat_health")
    @patch("app.api.local_health.get_qdrant_client")
    def test_local_health_returns_fail_for_provider_errors(
        self,
        mock_qdrant,
        mock_chat,
        mock_embedding,
        client: TestClient,
        auth_headers: dict,
        test_tenant,
        db_session: Session,
    ):
        settings = get_settings()
        field = _EMBEDDING_MODEL_FIELD.get(settings.embedding_provider.lower())
        current_model = getattr(settings, field, "unknown") if field else "unknown"
        test_tenant.index_embedding_provider = settings.embedding_provider
        test_tenant.index_embedding_model = current_model
        db_session.commit()

        mock_chat.return_value = {"provider": "ollama", "model": "llama3", "ok": False, "error": "ollama_unreachable"}
        mock_embedding.return_value = {"provider": "openai", "model": "text-embedding-3-small", "ok": True}
        qdrant_client = MagicMock()
        qdrant_client.get_collection.return_value = MagicMock()
        qdrant_client.scroll.return_value = ([MagicMock()], None)
        mock_qdrant.return_value = qdrant_client

        response = client.get(f"/api/local/health?tenant_id={test_tenant.id}", headers=auth_headers)
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "fail"
        checks = {check["id"]: check for check in payload["checks"]}
        assert checks["chat_provider"]["status"] == "fail"
        assert checks["index_embedding_match"]["status"] == "ok"

    def test_local_health_project_not_in_tenant_returns_404(
        self, client: TestClient, auth_headers: dict, test_tenant, other_tenant, db_session: Session
    ):
        other_project = Project(name="Other project", tenant_id=other_tenant.id)
        db_session.add(other_project)
        db_session.commit()
        db_session.refresh(other_project)

        response = client.get(
            f"/api/local/health?tenant_id={test_tenant.id}&project_id={other_project.id}",
            headers=auth_headers,
        )
        assert response.status_code == 404

    @patch("app.api.local_health.probe_embedding_health")
    @patch("app.api.local_health.probe_chat_health")
    @patch("app.api.local_health.get_qdrant_client")
    def test_local_health_includes_recent_jobs(
        self,
        mock_qdrant,
        mock_chat,
        mock_embedding,
        client: TestClient,
        auth_headers: dict,
        test_tenant,
        test_project,
        db_session: Session,
    ):
        mock_chat.return_value = {"provider": "openai", "model": "gpt-4o-mini", "ok": True}
        mock_embedding.return_value = {"provider": "openai", "model": "text-embedding-3-small", "ok": True}
        qdrant_client = MagicMock()
        qdrant_client.get_collection.return_value = MagicMock()
        qdrant_client.scroll.return_value = ([MagicMock()], None)
        mock_qdrant.return_value = qdrant_client

        db_session.add(
            IngestionJob(
                tenant_id=test_tenant.id,
                project_id=test_project.id,
                source_type="document",
                source_name="kb.pdf",
                status="completed",
            )
        )
        db_session.add(
            ReindexJob(
                tenant_id=test_tenant.id,
                project_id=test_project.id,
                status="running",
                sources_total=10,
                sources_done=3,
            )
        )
        db_session.commit()

        response = client.get(
            f"/api/local/health?tenant_id={test_tenant.id}&project_id={test_project.id}",
            headers=auth_headers,
        )
        assert response.status_code == 200
        payload = response.json()
        checks = {check["id"]: check for check in payload["checks"]}
        assert "latest_ingestion" in checks
        assert "latest_reindex" in checks
        assert checks["latest_reindex"]["status"] == "warn"

    @patch("app.api.local_health.probe_embedding_health")
    @patch("app.api.local_health.probe_chat_health")
    @patch("app.api.local_health.get_qdrant_client")
    def test_missing_reindex_job_is_ok_ingest_already_indexed(
        self,
        mock_qdrant,
        mock_chat,
        mock_embedding,
        client: TestClient,
        auth_headers: dict,
        test_tenant,
        test_project,
        db_session: Session,
    ):
        mock_chat.return_value = {"provider": "openai", "model": "gpt-4o-mini", "ok": True}
        mock_embedding.return_value = {"provider": "openai", "model": "text-embedding-3-small", "ok": True}
        qdrant_client = MagicMock()
        qdrant_client.get_collection.return_value = MagicMock()
        qdrant_client.scroll.return_value = ([MagicMock()], None)
        mock_qdrant.return_value = qdrant_client

        db_session.add(
            IngestionJob(
                tenant_id=test_tenant.id,
                project_id=test_project.id,
                source_type="document",
                source_name="payments-switch-runbook.md",
                status="completed",
            )
        )
        db_session.commit()

        response = client.get(
            f"/api/local/health?tenant_id={test_tenant.id}&project_id={test_project.id}",
            headers=auth_headers,
        )
        assert response.status_code == 200
        checks = {check["id"]: check for check in response.json()["checks"]}
        assert checks["latest_ingestion"]["status"] == "ok"
        assert checks["latest_reindex"]["status"] == "ok"
        assert "is required" in checks["latest_reindex"]["message"].lower()
