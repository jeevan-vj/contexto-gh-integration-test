import json
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.openai_compat import _adapt_contexto_sse_to_openai
from app.models.db import ApiKey, Project, Tenant, User
from app.security.api_keys import generate_api_key


async def _adapt(source, mode: str) -> str:
    chunks = [chunk async for chunk in _adapt_contexto_sse_to_openai(source, "chatcmpl-x", mode=mode)]
    return b"".join(chunks).decode("utf-8")


def _content_chunks(out: str) -> list[str]:
    parts: list[str] = []
    for line in out.split("\n"):
        if not line.startswith("data:") or line.strip() == "data: [DONE]":
            continue
        payload = json.loads(line[5:].strip())
        content = (payload.get("choices") or [{}])[0].get("delta", {}).get("content")
        if content:
            parts.append(content)
    return parts


def _content(out: str) -> str:
    return "".join(_content_chunks(out))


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
    def test_v1_stream_sse_headers(self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant):
        mock_compile.return_value = MagicMock(
            invoke=MagicMock(return_value={"final_answer": {"answer": "Hello", "confidence": 0.9, "citations": []}})
        )

        response = client.post(
            "/v1/chat/completions",
            headers={**auth_headers, "X-Contexto-Tenant-Id": str(test_tenant.id)},
            json={"messages": [{"role": "user", "content": "What is the policy?"}], "stream": True},
        )

        assert response.headers["cache-control"] == "no-cache, no-transform"
        assert response.headers["x-accel-buffering"] == "no"
        assert response.headers["x-contexto-completion-id"].startswith("chatcmpl-")

    async def test_v1_stream_forwards_ping(self):
        async def source():
            yield b": ping\n\n"
            yield b'data: {"type": "token", "payload": {"text": "Hi"}}\n\n'
            yield b'data: {"type": "done", "payload": {}}\n\n'

        out = b"".join([chunk async for chunk in _adapt_contexto_sse_to_openai(source(), "chatcmpl-x")])

        assert out.startswith(b": ping\n\n")
        assert b"[DONE]" in out

    async def test_v1_stream_error_becomes_error_chunk(self):
        async def source():
            yield b'data: {"type": "token", "payload": {"text": "Partial"}}\n\n'
            yield b'data: {"type": "error", "payload": {"code": "PROVIDER_TIMEOUT", "message": "Too slow", "retryable": true}}\n\n'

        out = await _adapt(source(), mode="live")
        data = [line[5:].strip() for line in out.split("\n") if line.startswith("data:")]

        assert data[-1] == "[DONE]"
        error = json.loads(data[-2])["error"]
        assert error == {"message": "Too slow", "type": "contexto_error", "code": "PROVIDER_TIMEOUT"}

    async def test_v1_stream_final_mode_streams_done_answer_only(self):
        async def source():
            yield b'data: {"type": "token", "payload": {"text": "Draft that verify removed. "}}\n\n'
            yield b'data: {"type": "answer_reset", "payload": {"reason": "verify_retry", "pass": 1}}\n\n'
            yield b'data: {"type": "token", "payload": {"text": "Verified answer"}}\n\n'
            yield b'data: {"type": "citation", "payload": {"source_name": "jira/APX-1"}}\n\n'
            answer = "Restart the payment worker, then drain the retry queue before reopening checkout."
            yield f'data: {{"type": "done", "payload": {{"answer": "{answer}"}}}}\n\n'.encode()

        out = await _adapt(source(), mode="final")
        text = _content(out)

        assert text == "Restart the payment worker, then drain the retry queue before reopening checkout."
        assert len(_content_chunks(out)) >= 2
        assert "Draft" not in out
        assert '"source_name": "jira/APX-1"' in out.split(": contexto-meta", 1)[1]
        assert "data: [DONE]" in out

    async def test_v1_stream_live_mode_marks_answer_reset(self):
        async def source():
            yield b'data: {"type": "token", "payload": {"text": "Draft. "}}\n\n'
            yield b'data: {"type": "answer_reset", "payload": {"reason": "verify_retry", "pass": 1}}\n\n'
            yield b'data: {"type": "token", "payload": {"text": "Verified."}}\n\n'
            yield b'data: {"type": "done", "payload": {"answer": "Verified."}}\n\n'

        out = await _adapt(source(), mode="live")

        assert _content(out) == "Draft. \n\n[Revised after verification]\n\nVerified."

    @patch("app.api.openai_compat.get_graph")
    def test_v1_nonstream_uses_done_answer(
        self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant
    ):
        def invoke(_input, config=None):
            q = config["configurable"]["stream_queue"]
            q.put("Draft with an unsupported claim that verify removed afterwards, plus more words. ")
            return {"final_answer": {"answer": "Verified answer.", "confidence": 0.9, "citations": []}}

        mock_compile.return_value = MagicMock(invoke=MagicMock(side_effect=invoke))

        response = client.post(
            "/v1/chat/completions",
            headers={**auth_headers, "X-Contexto-Tenant-Id": str(test_tenant.id)},
            json={"messages": [{"role": "user", "content": "How do we fix checkout?"}], "stream": False},
        )

        assert response.status_code == 200
        assert response.json()["choices"][0]["message"]["content"] == "Verified answer."

    @patch("app.api.openai_compat.get_graph")
    def test_v1_nonstream_error_returns_502(
        self, mock_compile, client: TestClient, auth_headers: dict, test_tenant: Tenant
    ):
        mock_compile.return_value = MagicMock(
            invoke=MagicMock(return_value={"error_node": "synthesis", "final_answer": {}})
        )

        response = client.post(
            "/v1/chat/completions",
            headers={**auth_headers, "X-Contexto-Tenant-Id": str(test_tenant.id)},
            json={"messages": [{"role": "user", "content": "How do we fix checkout?"}], "stream": False},
        )

        assert response.status_code == 502
        assert response.json()["error"]["code"] == "PIPELINE_ERROR"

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
