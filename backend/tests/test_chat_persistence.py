"""STREAM-004: each chat turn is a placeholder at start and exactly one terminal write."""

from __future__ import annotations

import json
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.stream_events import ChatCancelled
from app.api.chat import _stream_chat_response
from app.llm.errors import classify_llm_error
from app.models.db import ChatMessageDB, ChatSession, Project, Tenant, User
from app.models.schemas import ChatRequest
from tests.streaming_helpers import FakeRequest, collect, parse_sse

ANSWER = "Restart the payment worker, then drain the retry queue before reopening checkout."


@pytest.fixture
def chat_session(db_session: Session, test_user: User, test_tenant: Tenant, test_project: Project) -> ChatSession:
    session = ChatSession(user_id=test_user.id, tenant_id=test_tenant.id, project_id=test_project.id, title="New Chat")
    db_session.add(session)
    db_session.commit()
    db_session.refresh(session)
    return session


def _rows(db: Session, session_id: int) -> list[ChatMessageDB]:
    db.expire_all()
    return list(
        db.scalars(
            select(ChatMessageDB)
            .where(ChatMessageDB.session_id == session_id)
            .order_by(ChatMessageDB.created_at, ChatMessageDB.id)
        ).all()
    )


class AnswerGraph:
    def __init__(self, answer: str = ANSWER, on_invoke=None) -> None:
        self.answer = answer
        self.on_invoke = on_invoke
        self.inputs: list[dict] = []

    def invoke(self, invoke_input: dict, config: dict) -> dict:
        self.inputs.append(invoke_input)
        if self.on_invoke:
            self.on_invoke(config)
        config["configurable"]["stream_queue"].put(self.answer)
        return {"final_answer": {"answer": self.answer, "confidence": 0.8, "citations": []}, "agent_mode": "pipeline"}


class EndlessGraph:
    def invoke(self, _input: dict, config: dict) -> dict:
        q = config["configurable"]["stream_queue"]
        event = config["configurable"]["cancel_event"]
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if event.is_set():
                raise ChatCancelled()
            q.put("word ")
            time.sleep(0.01)
        return {"final_answer": {"answer": "never", "confidence": 0.1, "citations": []}}


class ErrorGraph:
    def invoke(self, _input: dict, config: dict) -> dict:
        config["configurable"]["stream_queue"].put("Partial reasoning before the provider failed. ")
        return {
            "error_node": "synthesis",
            "error_detail": classify_llm_error(type("RateLimitError", (Exception,), {})()).as_dict(),
            "final_answer": {},
        }


def _route(graph, db: Session, session: ChatSession, user: User, request: FakeRequest | None = None):
    return _stream_chat_response(
        agent=graph,
        invoke_input={},
        tenant_names=[],
        db=db,
        payload=ChatRequest(message="Why did checkout fail?", tenant_id=session.tenant_id, session_id=session.id),
        current_user={"id": user.id, "tenant_ids": [session.tenant_id]},
        attachments_json_str=None,
        stop=request or FakeRequest(),
    )


class TestTurnLifecycle:
    async def test_placeholder_committed_before_graph_starts(self, db_session, chat_session, test_user):
        seen: dict = {}

        def check(_config):
            rows = _rows(db_session, chat_session.id)
            seen["roles"] = [(r.role, r.status) for r in rows]
            seen["run_ids"] = {r.run_id for r in rows}

        await collect(_route(AnswerGraph(on_invoke=check), db_session, chat_session, test_user))

        assert seen["roles"] == [("user", "completed"), ("assistant", "streaming")]
        assert len(seen["run_ids"]) == 1 and None not in seen["run_ids"]

    async def test_first_frame_is_run_started_with_ids(self, db_session, chat_session, test_user):
        frames = await collect(_route(AnswerGraph(), db_session, chat_session, test_user))
        first = frames[0]
        rows = _rows(db_session, chat_session.id)

        assert first["type"] == "run_started"
        assert first["payload"]["run_id"] == rows[1].run_id
        assert first["payload"]["user_message_id"] == rows[0].id
        assert first["payload"]["assistant_message_id"] == rows[1].id
        assert first["payload"]["user_created_at"]

    async def test_run_started_without_session_has_null_ids(self, db_session):
        frames = await collect(
            _stream_chat_response(
                agent=AnswerGraph(),
                invoke_input={},
                tenant_names=[],
                db=db_session,
                payload=ChatRequest(message="Why did checkout fail?", tenant_id=1),
                current_user={"id": 1, "tenant_ids": [1]},
                attachments_json_str=None,
                stop=FakeRequest(),
            )
        )

        assert frames[0]["type"] == "run_started"
        assert frames[0]["payload"]["run_id"]
        assert frames[0]["payload"]["assistant_message_id"] is None
        assert frames[-1]["payload"]["run_id"] == frames[0]["payload"]["run_id"]

    async def test_completed_turn_matches_done_ids(self, db_session, chat_session, test_user):
        frames = await collect(_route(AnswerGraph(), db_session, chat_session, test_user))
        done = frames[-1]["payload"]
        rows = _rows(db_session, chat_session.id)

        assert frames[-1]["type"] == "done"
        assert done["assistant_message_id"] == rows[1].id
        assert done["user_message_id"] == rows[0].id
        assert done["run_id"] == rows[1].run_id
        assert done["session"]["title"].startswith("Why did checkout fail")
        assert rows[1].status == "completed"
        assert rows[1].content == ANSWER
        assert rows[1].confidence == 0.8

    async def test_answer_revised_is_persisted_in_trace(self, db_session, chat_session, test_user, client, auth_headers):
        class RevisedGraph(AnswerGraph):
            def invoke(self, invoke_input, config):
                config["configurable"]["stream_queue"].put("Draft answer the verifier later rewrote entirely. ")
                return {"final_answer": {"answer": ANSWER, "confidence": 0.8, "citations": []}}

        frames = await collect(_route(RevisedGraph(), db_session, chat_session, test_user))
        rows = _rows(db_session, chat_session.id)
        page = client.get(f"/api/sessions/{chat_session.id}/messages", headers=auth_headers).json()

        assert frames[-1]["payload"]["answer_revised"] is True
        assert json.loads(rows[1].agent_trace_json)["answer_revised"] is True
        assert page["messages"][1]["answer_revised"] is True
        assert page["messages"][0]["answer_revised"] is False

    async def test_disconnect_marks_interrupted_with_streamed_text(self, db_session, chat_session, test_user):
        await collect(_route(EndlessGraph(), db_session, chat_session, test_user, FakeRequest(disconnect_after_polls=40)))
        rows = _rows(db_session, chat_session.id)

        assert [r.role for r in rows] == ["user", "assistant"]
        assert rows[1].status == "interrupted"
        assert rows[1].content.startswith("word word")
        assert rows[1].confidence is None
        assert rows[1].citations_json is None

    async def test_pipeline_error_marks_failed_with_error_code(self, db_session, chat_session, test_user):
        frames = await collect(_route(ErrorGraph(), db_session, chat_session, test_user))
        rows = _rows(db_session, chat_session.id)

        assert frames[-1]["type"] == "error"
        assert rows[1].status == "failed"
        assert rows[1].content == "Partial reasoning before the provider failed. "
        assert json.loads(rows[1].agent_trace_json) == {"error_code": "PROVIDER_RATE_LIMITED"}

    async def test_unknown_session_yields_save_failed(self, db_session, chat_session, test_user):
        chat_session.id = 99999
        frames = await collect(_route(AnswerGraph(), db_session, chat_session, test_user))

        assert frames[-1]["type"] == "error"
        assert frames[-1]["payload"]["code"] == "SESSION_SAVE_FAILED"


def _post_chat(client: TestClient, headers: dict, session: ChatSession, **extra) -> list[dict]:
    body = {"message": "How do we restart the payment worker safely?", "tenant_id": session.tenant_id,
            "project_id": session.project_id, "session_id": session.id, **extra}
    response = client.post("/api/chat", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return parse_sse(response.content)


class TestChatEndpointPersistence:
    @patch("app.api.chat.get_graph")
    def test_client_skip_user_message_save_ignored(self, mock_graph, client, auth_headers, db_session, chat_session):
        mock_graph.return_value = AnswerGraph()

        _post_chat(client, auth_headers, chat_session, skip_user_message_save=True)
        rows = _rows(db_session, chat_session.id)

        assert [(r.role, r.status) for r in rows] == [("user", "completed"), ("assistant", "completed")]

    @patch("app.api.chat.get_graph")
    def test_interrupted_assistant_excluded_from_next_turn_history(
        self, mock_graph, client, auth_headers, db_session, chat_session
    ):
        db_session.add_all(
            [
                ChatMessageDB(session_id=chat_session.id, role="user", content="Earlier question"),
                ChatMessageDB(session_id=chat_session.id, role="assistant", content="Half an answer", status="interrupted"),
                ChatMessageDB(session_id=chat_session.id, role="assistant", content="Broken", status="failed"),
            ]
        )
        db_session.commit()
        graph = AnswerGraph()
        mock_graph.return_value = graph

        _post_chat(client, auth_headers, chat_session)
        history = graph.inputs[0]["chat_history"]

        assert {"role": "user", "content": "Earlier question"} in history
        assert not any(m["content"] in ("Half an answer", "Broken") for m in history)
