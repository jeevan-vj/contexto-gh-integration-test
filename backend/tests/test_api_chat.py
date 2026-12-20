import json
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.models.db import Project, Tenant

STREAMED_ANSWER = (
    "Restart the payment worker, drain the retry queue, then confirm the settlement batch "
    "completes before you reopen the checkout path for customers."
)

class TestChatEndpoint:
    @patch("app.api.chat.get_graph")
    def test_chat_success(self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "message": "How to configure auth?",
            "tenant_id": test_tenant.id,
            "project_id": test_project.id,
            "needs_clarification": False,
            "final_answer": {
                "answer": "Configure OAuth2 in settings.",
                "confidence": 0.9,
                "citations": [{"source_name": "guide.pdf", "source_type": "document", "snippet": "OAuth2 setup..."}],
            },
        }

        response = client.post(
            "/api/chat",
            json={"message": "How to configure auth?", "tenant_id": test_tenant.id, "project_id": test_project.id},
            headers=auth_headers,
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "text/event-stream; charset=utf-8"

        content = response.content.decode("utf-8")
        assert "data:" in content

    @patch("app.api.chat.get_graph")
    def test_explicit_web_search_passes_request_to_agent(
        self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant
    ):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "message": "Find current guidance",
            "tenant_id": test_tenant.id,
            "needs_clarification": False,
            "final_answer": {"answer": "Combined answer", "confidence": 0.8, "citations": []},
        }

        with patch("app.api.chat.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                rag_web_search_enabled=True,
                tavily_api_key="test-key",
                agent_default_mode="pipeline",
                rate_limit_enabled=False,
                rate_limit_chat_per_minute=60,
                chat_disconnect_grace_seconds=30.0,
                chat_sse_heartbeat_seconds=15.0,
            )
            response = client.post(
                "/api/chat",
                json={"message": "Find current guidance", "tenant_id": test_tenant.id, "web_search": True},
                headers=auth_headers,
            )

        assert response.status_code == 200
        invoke_input = mock_graph.invoke.call_args.args[0]
        assert invoke_input["web_search_requested"] is True

    @pytest.mark.parametrize(
        ("enabled", "api_key"),
        [(False, "test-key"), (True, "")],
    )
    def test_explicit_web_search_rejects_unavailable_configuration(
        self,
        enabled: bool,
        api_key: str,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
    ):
        with patch("app.api.chat.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                rag_web_search_enabled=enabled,
                tavily_api_key=api_key,
                rate_limit_enabled=False,
                rate_limit_chat_per_minute=60,
                chat_disconnect_grace_seconds=30.0,
                chat_sse_heartbeat_seconds=15.0,
            )
            response = client.post(
                "/api/chat",
                json={"message": "Find current guidance", "tenant_id": test_tenant.id, "web_search": True},
                headers=auth_headers,
            )

        assert response.status_code == 503
        assert "Web search is unavailable" in response.json()["detail"]
        assert "test-key" not in response.text

    def test_explicit_web_search_rejects_strict_policy_mode(
        self, client: TestClient, auth_headers: dict, test_tenant: Tenant
    ):
        with patch("app.api.chat.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                rag_web_search_enabled=True,
                tavily_api_key="test-key",
                policy_mode_strict=True,
                rate_limit_enabled=False,
                rate_limit_chat_per_minute=60,
                chat_disconnect_grace_seconds=30.0,
                chat_sse_heartbeat_seconds=15.0,
            )
            response = client.post(
                "/api/chat",
                json={
                    "message": "Find current policy",
                    "tenant_id": test_tenant.id,
                    "agent_mode": "policy_compliance",
                    "web_search": True,
                },
                headers=auth_headers,
            )

        assert response.status_code == 422
        assert "strict policy" in response.json()["detail"].lower()

    @patch("app.api.chat.get_graph")
    def test_chat_streams_tokens(self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "message": "Test",
            "tenant_id": test_tenant.id,
            "needs_clarification": False,
            "final_answer": {"answer": "Word1 Word2 Word3", "confidence": 0.8, "citations": []},
        }

        response = client.post(
            "/api/chat",
            json={"message": "Test question here", "tenant_id": test_tenant.id},
            headers=auth_headers,
        )

        events = [line for line in response.content.decode("utf-8").split("\n") if line.startswith("data:")]
        token_events = [e for e in events if '"type": "token"' in e or '"type":"token"' in e]
        assert len(token_events) >= 3

    def test_chat_unauthorized_tenant(self, client: TestClient, auth_headers: dict, other_tenant: Tenant):
        response = client.post(
            "/api/chat",
            json={"message": "Test question", "tenant_id": other_tenant.id},
            headers=auth_headers,
        )
        assert response.status_code == 403

    def test_chat_no_auth(self, client: TestClient, test_tenant: Tenant):
        response = client.post(
            "/api/chat",
            json={"message": "Test question", "tenant_id": test_tenant.id},
        )
        assert response.status_code == 401

    def test_chat_empty_message(self, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        response = client.post(
            "/api/chat",
            json={"message": "", "tenant_id": test_tenant.id},
            headers=auth_headers,
        )
        assert response.status_code == 422

    def test_chat_missing_tenant_id(self, client: TestClient, auth_headers: dict):
        response = client.post(
            "/api/chat",
            json={"message": "Test question"},
            headers=auth_headers,
        )
        assert response.status_code == 422

    @patch("app.api.chat.get_graph")
    def test_chat_redacts_pii(self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "message": "Test",
            "tenant_id": test_tenant.id,
            "needs_clarification": False,
            "final_answer": {"answer": "Contact john@example.com for help.", "confidence": 0.8, "citations": []},
        }

        response = client.post(
            "/api/chat",
            json={"message": "How to get help?", "tenant_id": test_tenant.id},
            headers=auth_headers,
        )

        content = response.content.decode("utf-8")
        assert "john@example.com" not in content
        assert "[REDACTED]" in content

    @patch("app.api.chat.get_graph")
    def test_chat_clarify_fast_path_skips_graph(self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        """Gatekeeper clarify fast-path must not invoke the full LangGraph pipeline."""
        response = client.post(
            "/api/chat",
            json={"message": "help", "tenant_id": test_tenant.id},
            headers=auth_headers,
        )
        assert response.status_code == 200
        mock_compile.assert_not_called()
        content = response.content.decode("utf-8")
        assert '"type": "status"' in content or '"type":"status"' in content
        assert '"type": "token"' in content or '"type":"token"' in content
        assert "clarify" in content.lower()

    @patch("app.api.chat.get_graph")
    def test_chat_response_sse_headers(self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        mock_compile.return_value = MagicMock(
            invoke=MagicMock(return_value={"final_answer": {"answer": "Hi", "confidence": 0.9, "citations": []}})
        )

        for message in ("help", "How do we restart the payment worker?"):
            response = client.post("/api/chat", json={"message": message, "tenant_id": test_tenant.id}, headers=auth_headers)
            assert response.headers["cache-control"] == "no-cache, no-transform", message
            assert response.headers["x-accel-buffering"] == "no", message

    @patch("app.api.chat.get_graph")
    def test_chat_sse_error_event_on_invoke_failure(self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.side_effect = RuntimeError("boom")

        response = client.post(
            "/api/chat",
            json={"message": "What is the refund policy?", "tenant_id": test_tenant.id},
            headers=auth_headers,
        )
        assert response.status_code == 200
        content = response.content.decode("utf-8")
        assert '"type": "error"' in content or '"type":"error"' in content
        assert "STREAM_FAILED" in content

    @patch("app.api.chat.get_graph")
    def test_chat_done_event(self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "message": "Test",
            "tenant_id": test_tenant.id,
            "needs_clarification": False,
            "final_answer": {"answer": "Answer", "confidence": 0.9, "citations": []},
        }

        response = client.post(
            "/api/chat",
            json={"message": "Test question here", "tenant_id": test_tenant.id},
            headers=auth_headers,
        )

        content = response.content.decode("utf-8")
        assert '"type":"done"' in content or '"type": "done"' in content

    @patch("app.api.chat.get_graph")
    def test_chat_grounded_response_with_citations(self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant, test_project: Project):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "message": "How to configure auth?",
            "tenant_id": test_tenant.id,
            "project_id": test_project.id,
            "needs_clarification": False,
            "insufficient_evidence": False,
            "final_answer": {
                "answer": "[KB] Configure OAuth2 in settings.",
                "confidence": 0.9,
                "citations": [
                    {"source_name": "guide.pdf", "source_type": "document", "snippet": "OAuth2 setup...", "source_url": "/api/documents/1/1/guide.pdf", "page": 5}
                ],
                "used_general_knowledge": False,
            },
        }

        response = client.post(
            "/api/chat",
            json={"message": "How to configure auth?", "tenant_id": test_tenant.id, "project_id": test_project.id},
            headers=auth_headers,
        )
        assert response.status_code == 200

        content = response.content.decode("utf-8")
        events = [line for line in content.split("\n") if line.startswith("data:")]

        citation_events = [e for e in events if '"type":"citation"' in e or '"type": "citation"' in e]
        assert len(citation_events) == 1

        citation_data = json.loads(citation_events[0].replace("data: ", ""))
        assert citation_data["payload"]["source_name"] == "guide.pdf"
        assert citation_data["payload"]["page"] == 5

    @patch("app.api.chat.get_graph")
    def test_chat_insufficient_evidence_response(self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        from app.agents.synthesis import INSUFFICIENT_EVIDENCE_RESPONSE

        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "message": "Unknown topic",
            "tenant_id": test_tenant.id,
            "needs_clarification": False,
            "insufficient_evidence": True,
            "final_answer": {
                "answer": INSUFFICIENT_EVIDENCE_RESPONSE,
                "confidence": 0.0,
                "citations": [],
                "used_general_knowledge": False,
            },
        }

        response = client.post(
            "/api/chat",
            json={"message": "What is the meaning of life?", "tenant_id": test_tenant.id},
            headers=auth_headers,
        )
        assert response.status_code == 200

        content = response.content.decode("utf-8")
        reconstructed = "".join(
            json.loads(line.replace("data: ", ""))["payload"].get("text", "")
            for line in content.split("\n")
            if line.startswith("data:") and '"type":"token"' in line or '"type": "token"' in line
        )
        assert "don't have enough information" in reconstructed.lower()

        events = [line for line in content.split("\n") if line.startswith("data:")]
        citation_events = [e for e in events if '"type":"citation"' in e or '"type": "citation"' in e]
        assert len(citation_events) == 0

    @patch("app.api.chat.get_graph")
    def test_chat_sse_event_sequence(self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "message": "Test",
            "tenant_id": test_tenant.id,
            "needs_clarification": False,
            "final_answer": {
                "answer": "Word1 Word2",
                "confidence": 0.9,
                "citations": [{"source_name": "doc.pdf", "source_type": "document", "snippet": "text"}],
            },
        }

        response = client.post(
            "/api/chat",
            json={"message": "Test question here", "tenant_id": test_tenant.id},
            headers=auth_headers,
        )

        content = response.content.decode("utf-8")
        events = [line for line in content.split("\n") if line.startswith("data:")]

        token_events = [e for e in events if '"type":"token"' in e or '"type": "token"' in e]
        citation_events = [e for e in events if '"type":"citation"' in e or '"type": "citation"' in e]
        done_events = [e for e in events if '"type":"done"' in e or '"type": "done"' in e]

        assert len(token_events) >= 2
        assert len(citation_events) == 1
        assert len(done_events) == 1

        last_event = events[-1]
        assert '"type":"done"' in last_event or '"type": "done"' in last_event

    @patch("app.api.chat.get_graph")
    def test_chat_true_token_streaming_via_queue(
        self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant
    ):
        """Verify true streaming: when synthesis puts tokens in queue, they stream as received."""
        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph

        def invoke_with_queue(input, config=None):
            result = {
                "message": "Test",
                "tenant_id": test_tenant.id,
                "agent_mode": "fix_plan",
                "mode_summary": {"fix_steps": ["step 1"]},
                "web_search_used": True,
                "web_search_result_count": 2,
                "web_search_degraded": False,
                "context_graph_used": True,
                "context_graph_result_count": 3,
                "context_graph_latency_ms": 12,
                "context_graph_degraded": False,
                "needs_clarification": False,
                "final_answer": {
                    "answer": STREAMED_ANSWER,
                    "confidence": 0.85,
                    "citations": [],
                },
                "node_timings": {"gatekeeper": 1, "retrieve": 10, "rerank": 5, "synthesis": 100},
            }
            q = (config or {}).get("configurable", {}).get("stream_queue") or (config or {}).get("configurable", {}).get("token_queue")
            if q:
                q.put(
                    {
                        "event": "agent_step",
                        "step": "verify",
                        "detail": "Removed unsupported claim",
                        "data": {"faithfulness": 0.88},
                        "mode": "fix_plan",
                        "step_kind": "verification",
                    }
                )
                for word in result["final_answer"]["answer"].split():
                    q.put(word + " ")
            result["verification"] = {
                "enabled": True,
                "faithfulness": 0.88,
                "unsupported_claims": [],
                "verdict": "grounded",
            }
            result["agent_steps"] = [
                {
                    "step": "verify",
                    "detail": "Removed unsupported claim",
                    "data": {"faithfulness": 0.88},
                    "mode": "fix_plan",
                    "step_kind": "verification",
                }
            ]
            return result

        mock_graph.invoke.side_effect = invoke_with_queue

        response = client.post(
            "/api/chat",
            json={"message": "Test question here please", "tenant_id": test_tenant.id},
            headers=auth_headers,
        )
        assert response.status_code == 200

        content = response.content.decode("utf-8")
        events = [line for line in content.split("\n") if line.startswith("data:")]
        token_events = [e for e in events if '"type": "token"' in e or '"type":"token"' in e]
        agent_step_events = [e for e in events if '"type": "agent_step"' in e or '"type":"agent_step"' in e]
        done_events = [e for e in events if '"type": "done"' in e or '"type":"done"' in e]

        assert token_events
        assert len(agent_step_events) == 1
        assert len(done_events) == 1
        step_data = json.loads(agent_step_events[0].replace("data: ", ""))
        assert step_data["payload"]["step"] == "verify"
        assert step_data["payload"]["mode"] == "fix_plan"
        assert step_data["payload"]["step_kind"] == "verification"
        done_data = json.loads(done_events[0].replace("data: ", ""))
        assert done_data["payload"]["confidence"] == 0.85
        assert done_data["payload"]["answer"] == STREAMED_ANSWER
        streamed = "".join(json.loads(e.replace("data: ", ""))["payload"]["text"] for e in token_events)
        assert streamed.split() == STREAMED_ANSWER.split()
        assert "node_timings" in done_data["payload"]
        assert done_data["payload"]["verification"]["faithfulness"] == 0.88
        assert done_data["payload"]["agent_steps"][0]["step"] == "verify"
        assert done_data["payload"]["agent_mode"] == "fix_plan"
        assert done_data["payload"]["mode_summary"]["fix_steps"][0] == "step 1"
        assert done_data["payload"]["web_search_used"] is True
        assert done_data["payload"]["web_search_result_count"] == 2
        assert done_data["payload"]["web_search_degraded"] is False
        assert done_data["payload"]["context_graph_used"] is True
        assert done_data["payload"]["context_graph_result_count"] == 3
        assert done_data["payload"]["context_graph_latency_ms"] == 12
        assert done_data["payload"]["context_graph_degraded"] is False

    @patch("app.api.chat.get_graph")
    def test_chat_done_event_includes_persisted_session_message_ids(
        self,
        mock_compile,
        client: TestClient,
        auth_headers: dict,
        test_tenant: Tenant,
        test_project: Project,
    ):
        session_response = client.post(
            "/api/sessions",
            json={
                "tenant_id": test_tenant.id,
                "project_id": test_project.id,
                "title": "New Chat",
            },
            headers=auth_headers,
        )
        assert session_response.status_code == 201
        session_id = session_response.json()["id"]

        mock_graph = MagicMock()
        mock_compile.return_value = mock_graph
        mock_graph.invoke.return_value = {
            "message": "Persist this answer",
            "tenant_id": test_tenant.id,
            "project_id": test_project.id,
            "needs_clarification": False,
            "final_answer": {"answer": "Saved answer", "confidence": 0.9, "citations": []},
        }

        response = client.post(
            "/api/chat",
            json={
                "message": "Persist this answer",
                "tenant_id": test_tenant.id,
                "project_id": test_project.id,
                "session_id": session_id,
            },
            headers=auth_headers,
        )
        assert response.status_code == 200

        done_event = next(
            line
            for line in response.content.decode("utf-8").split("\n")
            if line.startswith("data:") and ('"type":"done"' in line or '"type": "done"' in line)
        )
        payload = json.loads(done_event.removeprefix("data: "))["payload"]
        assert isinstance(payload["user_message_id"], int)
        assert isinstance(payload["assistant_message_id"], int)
        assert payload["user_created_at"]
        assert payload["assistant_created_at"]
        assert payload["session"]["id"] == session_id
        assert payload["session"]["title"] == "Persist this answer"
        assert payload["session"]["scope_mode"] == "scoped"
