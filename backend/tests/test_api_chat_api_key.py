import json
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.db import ApiKey, Project, Tenant, User
from app.security.api_keys import generate_api_key


class TestChatApiKeyAuth:
    @patch("app.api.chat.get_graph")
    def test_chat_api_key_stream_success(
        self,
        mock_compile,
        client: TestClient,
        db_session: Session,
        test_user: User,
        test_tenant: Tenant,
    ):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "message": "Test",
            "tenant_id": test_tenant.id,
            "needs_clarification": False,
            "final_answer": {"answer": "Token stream answer", "confidence": 0.8, "citations": []},
        }

        full_key, key_hash, key_prefix = generate_api_key()
        db_session.add(
            ApiKey(
                tenant_id=test_tenant.id,
                user_id=test_user.id,
                name="chat-api-key",
                key_hash=key_hash,
                key_prefix=key_prefix,
            )
        )
        db_session.commit()

        response = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {full_key}"},
            json={"message": "What is the policy?", "tenant_id": test_tenant.id},
        )
        assert response.status_code == 200
        content = response.content.decode("utf-8")
        assert '"type":"token"' in content or '"type": "token"' in content
        assert '"type":"done"' in content or '"type": "done"' in content

    @patch("app.api.chat.get_graph")
    def test_chat_api_key_rejects_cross_tenant(
        self,
        mock_compile,
        client: TestClient,
        db_session: Session,
        test_user: User,
        test_tenant: Tenant,
        other_tenant: Tenant,
    ):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph

        full_key, key_hash, key_prefix = generate_api_key()
        db_session.add(
            ApiKey(
                tenant_id=test_tenant.id,
                user_id=test_user.id,
                name="chat-api-key",
                key_hash=key_hash,
                key_prefix=key_prefix,
            )
        )
        db_session.commit()

        response = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {full_key}"},
            json={"message": "What is the policy?", "tenant_id": other_tenant.id},
        )
        assert response.status_code == 403

    def test_chat_api_key_missing_bearer(self, client: TestClient, test_tenant: Tenant):
        response = client.post("/api/chat", json={"message": "What is the policy?", "tenant_id": test_tenant.id})
        assert response.status_code == 401

    @patch("app.api.chat.get_graph")
    def test_chat_project_scoped_key_rejects_other_project(
        self,
        mock_compile,
        client: TestClient,
        db_session: Session,
        test_user: User,
        test_tenant: Tenant,
        test_project,
    ):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph

        other_project = Project(name="Other", tenant_id=test_tenant.id)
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
            "/api/chat",
            headers={"Authorization": f"Bearer {full_key}"},
            json={
                "message": "What is the policy?",
                "tenant_id": test_tenant.id,
                "project_id": other_project.id,
            },
        )
        assert response.status_code == 403
        mock_graph.invoke.assert_not_called()

    @patch("app.api.chat.get_graph")
    def test_chat_project_scoped_key_omitted_project_uses_key_scope(
        self,
        mock_compile,
        client: TestClient,
        db_session: Session,
        test_user: User,
        test_tenant: Tenant,
        test_project,
    ):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "message": "Test",
            "tenant_id": test_tenant.id,
            "project_id": test_project.id,
            "needs_clarification": False,
            "final_answer": {"answer": "Scoped", "confidence": 0.8, "citations": []},
        }

        full_key, key_hash, key_prefix = generate_api_key()
        db_session.add(
            ApiKey(
                tenant_id=test_tenant.id,
                project_id=test_project.id,
                user_id=test_user.id,
                name="scoped-omit",
                key_hash=key_hash,
                key_prefix=key_prefix,
            )
        )
        db_session.commit()

        response = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {full_key}"},
            json={"message": "What is the policy?", "tenant_id": test_tenant.id},
        )
        assert response.status_code == 200
        assert mock_graph.invoke.called
        assert mock_graph.invoke.call_args.args[0]["project_id"] == test_project.id

    @patch("app.api.chat.get_graph")
    def test_chat_api_key_passes_agent_mode(
        self,
        mock_compile,
        client: TestClient,
        db_session: Session,
        test_user: User,
        test_tenant: Tenant,
    ):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph

        def invoke_with_mode(invoke_input, config=None):
            assert invoke_input["agent_mode"] == "root_cause"
            return {
                "message": invoke_input["message"],
                "tenant_id": invoke_input["tenant_id"],
                "agent_mode": invoke_input["agent_mode"],
                "needs_clarification": False,
                "final_answer": {"answer": "Likely root cause", "confidence": 0.9, "citations": []},
            }

        mock_graph.invoke.side_effect = invoke_with_mode

        full_key, key_hash, key_prefix = generate_api_key()
        db_session.add(
            ApiKey(
                tenant_id=test_tenant.id,
                user_id=test_user.id,
                name="chat-api-key",
                key_hash=key_hash,
                key_prefix=key_prefix,
            )
        )
        db_session.commit()

        response = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {full_key}"},
            json={"message": "What broke?", "tenant_id": test_tenant.id, "agent_mode": "root_cause"},
        )
        assert response.status_code == 200

        done_line = next(
            line for line in response.content.decode("utf-8").split("\n") if line.startswith("data:") and '"done"' in line
        )
        done_payload = json.loads(done_line.replace("data: ", ""))["payload"]
        assert done_payload["agent_mode"] == "root_cause"
