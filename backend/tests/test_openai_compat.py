import json
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.db import ApiKey, Project, Tenant, User
from app.security.api_keys import generate_api_key


class TestOpenAICompat:
    @patch("app.api.openai_compat.get_graph")
    def test_chat_completions_passes_agent_mode(
        self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant
    ):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph

        def invoke_with_mode(invoke_input, config=None):
            assert invoke_input["agent_mode"] == "fix_plan"
            return {
                "message": invoke_input["message"],
                "tenant_id": test_tenant.id,
                "agent_mode": "fix_plan",
                "needs_clarification": False,
                "final_answer": {"answer": "Fix plan output", "confidence": 0.9, "citations": []},
            }

        mock_graph.invoke.side_effect = invoke_with_mode

        response = client.post(
            "/v1/chat/completions",
            headers={
                **auth_headers,
                "X-Contexto-Tenant-Id": str(test_tenant.id),
            },
            json={
                "messages": [{"role": "user", "content": "How do we fix this?"}],
                "stream": False,
                "agent_mode": "fix_plan",
            },
        )
        assert response.status_code == 200
        assert response.json()["choices"][0]["message"]["content"]

    @patch("app.api.openai_compat.get_graph")
    def test_chat_completions_jwt_stream(
        self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant
    ):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "message": "Test",
            "tenant_id": test_tenant.id,
            "needs_clarification": False,
            "final_answer": {"answer": "Hello world", "confidence": 0.9, "citations": []},
            "node_timings": {},
        }

        response = client.post(
            "/v1/chat/completions",
            headers={
                **auth_headers,
                "X-Contexto-Tenant-Id": str(test_tenant.id),
            },
            json={
                "model": "openai/gpt-4o-mini",
                "messages": [{"role": "user", "content": "What is the policy?"}],
                "stream": True,
            },
        )
        assert response.status_code == 200
        content = response.content.decode("utf-8")
        assert "chat.completion.chunk" in content
        assert "[DONE]" in content

    @patch("app.api.openai_compat.get_graph")
    def test_chat_completions_api_key(
        self, mock_compile, client: TestClient, db_session, test_user, test_tenant: Tenant
    ):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "final_answer": {"answer": "KB answer", "confidence": 0.8, "citations": []},
        }

        full_key, key_hash, key_prefix = generate_api_key()
        db_session.add(
            ApiKey(
                tenant_id=test_tenant.id,
                user_id=test_user.id,
                name="e2e",
                key_hash=key_hash,
                key_prefix=key_prefix,
            )
        )
        db_session.commit()

        response = client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {full_key}"},
            json={
                "messages": [{"role": "user", "content": "What is the refund policy?"}],
                "stream": False,
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["choices"][0]["message"]["content"]

    def test_chat_completions_rejects_invalid_agent_mode(
        self, client: TestClient, auth_headers: dict, test_tenant: Tenant
    ):
        response = client.post(
            "/v1/chat/completions",
            headers={
                **auth_headers,
                "X-Contexto-Tenant-Id": str(test_tenant.id),
            },
            json={
                "messages": [{"role": "user", "content": "What now?"}],
                "stream": False,
                "agent_mode": "invalid_mode",
            },
        )
        assert response.status_code == 422

    def test_chat_completions_rejects_revoked_api_key(
        self, client: TestClient, db_session: Session, test_user: User, test_tenant: Tenant
    ):
        full_key, key_hash, key_prefix = generate_api_key()
        db_session.add(
            ApiKey(
                tenant_id=test_tenant.id,
                user_id=test_user.id,
                name="revoked",
                key_hash=key_hash,
                key_prefix=key_prefix,
                is_active=False,
            )
        )
        db_session.commit()

        response = client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {full_key}"},
            json={
                "messages": [{"role": "user", "content": "What is the refund policy?"}],
                "stream": False,
            },
        )
        assert response.status_code == 401

    @patch("app.api.openai_compat.get_graph")
    def test_project_scoped_key_cannot_widen_via_headers(
        self,
        mock_compile,
        client: TestClient,
        db_session: Session,
        test_user: User,
        test_tenant: Tenant,
        test_project: Project,
    ):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph

        other_project = Project(name="Other Project", tenant_id=test_tenant.id)
        db_session.add(other_project)
        db_session.commit()
        db_session.refresh(other_project)

        full_key, key_hash, key_prefix = generate_api_key()
        db_session.add(
            ApiKey(
                tenant_id=test_tenant.id,
                project_id=test_project.id,
                user_id=test_user.id,
                name="scoped",
                key_hash=key_hash,
                key_prefix=key_prefix,
            )
        )
        db_session.commit()

        response = client.post(
            "/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {full_key}",
                "X-Contexto-Project-Id": str(other_project.id),
            },
            json={
                "messages": [{"role": "user", "content": "What is the refund policy?"}],
                "stream": False,
            },
        )
        assert response.status_code == 403
        mock_graph.invoke.assert_not_called()

    @patch("app.api.openai_compat.get_graph")
    def test_project_scoped_key_allows_matching_header(
        self,
        mock_compile,
        client: TestClient,
        db_session: Session,
        test_user: User,
        test_tenant: Tenant,
        test_project: Project,
    ):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "final_answer": {"answer": "Scoped answer", "confidence": 0.8, "citations": []},
        }

        full_key, key_hash, key_prefix = generate_api_key()
        db_session.add(
            ApiKey(
                tenant_id=test_tenant.id,
                project_id=test_project.id,
                user_id=test_user.id,
                name="scoped-ok",
                key_hash=key_hash,
                key_prefix=key_prefix,
            )
        )
        db_session.commit()

        response = client.post(
            "/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {full_key}",
                "X-Contexto-Project-Id": str(test_project.id),
            },
            json={
                "messages": [{"role": "user", "content": "What is the refund policy?"}],
                "stream": False,
            },
        )
        assert response.status_code == 200
        assert mock_graph.invoke.called
        invoke_input = mock_graph.invoke.call_args.args[0]
        assert invoke_input["project_id"] == test_project.id
