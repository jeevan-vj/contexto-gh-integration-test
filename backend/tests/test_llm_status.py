"""TDD: LLM and embedding provider health endpoint."""

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


class TestLlmStatusEndpoint:
    @patch("app.api.llm_status.probe_embedding_health")
    @patch("app.api.llm_status.probe_chat_health")
    def test_llm_status_returns_chat_and_embedding(
        self, mock_chat, mock_embed, client: TestClient, auth_headers: dict
    ):
        mock_chat.return_value = {"provider": "openai", "ok": True, "model": "gpt-4o-mini"}
        mock_embed.return_value = {
            "provider": "openai",
            "ok": True,
            "model": "text-embedding-3-small",
            "dimension": 1536,
        }

        response = client.get("/api/llm/status", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["chat"]["ok"] is True
        assert data["embedding"]["ok"] is True
        assert data["embedding"]["dimension"] == 1536
        assert "rag_profile" in data

    def test_llm_status_requires_auth(self, client: TestClient):
        response = client.get("/api/llm/status")
        assert response.status_code == 401


class TestIndexMetadataEndpoint:
    def test_index_metadata_mismatch(
        self, client: TestClient, auth_headers: dict, test_tenant, db_session
    ):
        test_tenant.index_embedding_provider = "openai"
        test_tenant.index_embedding_model = "text-embedding-3-small"
        db_session.commit()

        response = client.get(
            f"/api/llm/index-metadata/{test_tenant.id}",
            headers=auth_headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["indexed"] is True
        assert "mismatch" in data
        assert data["index_embedding_model"] == "text-embedding-3-small"

    def test_index_metadata_requires_auth(self, client: TestClient):
        response = client.get("/api/llm/index-metadata/1")
        assert response.status_code == 401
