"""STREAM-008: chat runs outlive the HTTP response, carry sequence ids, and support reattach and cancel."""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.stream_events import ChatCancelled, format_sse
from app.api.chat import _stream_chat_response
from app.chat_runs.event_log import InMemoryRunEventLog, RedisRunEventLog, get_run_event_log
from app.chat_runs.runner import RunStopSignal, pump_run
from app.chat_runs.stream import tail_run
from app.models.db import ChatMessageDB, ChatSession, Project, Tenant, User
from app.models.schemas import ChatRequest
from app.security.auth import create_access_token, hash_password
from tests.streaming_helpers import parse_sse


@pytest.fixture
def run_log():
    log = InMemoryRunEventLog()
    with patch("app.api.chat_runs.get_run_event_log", return_value=log), patch(
        "app.api.chat.get_run_event_log", return_value=log
    ):
        yield log


@pytest.fixture
def chat_session(db_session: Session, test_user: User, test_tenant: Tenant, test_project: Project) -> ChatSession:
    session = ChatSession(user_id=test_user.id, tenant_id=test_tenant.id, project_id=test_project.id, title="Runs")
    db_session.add(session)
    db_session.commit()
    db_session.refresh(session)
    return session


def _assistant_row(db: Session, session: ChatSession, *, status: str, content: str = "", trace: dict | None = None):
    run_id = str(uuid.uuid4())
    db.add(ChatMessageDB(session_id=session.id, role="user", content="Why did checkout fail?", status="completed"))
    row = ChatMessageDB(
        session_id=session.id,
        role="assistant",
        content=content,
        status=status,
        run_id=run_id,
        agent_trace_json=json.dumps(trace) if trace else None,
    )
    db.add(row)
    db.commit()
    return run_id, row.id


def _frames(body: bytes) -> list[dict]:
    return parse_sse(body)


def _ids(body: bytes) -> list[int]:
    return [int(line[4:]) for line in body.decode().splitlines() if line.startswith("id: ")]


async def _frames_from(*events: tuple[str, dict], delay: float = 0.0):
    for event_type, payload in events:
        if delay:
            await asyncio.sleep(delay)
        yield format_sse(event_type, payload)


class NeverStop:
    async def stop_reason(self) -> str | None:
        return None


async def _collect_tail(log, run_id: str, after: int = 0) -> bytes:
    chunks = [chunk async for chunk in tail_run(log, run_id, after, heartbeat_seconds=5, touch_seconds=0.05)]
    return b"".join(chunks)


def test_tests_never_use_the_redis_run_log():
    get_run_event_log.cache_clear()
    try:
        assert isinstance(get_run_event_log(), InMemoryRunEventLog)
    finally:
        get_run_event_log.cache_clear()


class TestSequencedLog:
    async def test_frames_have_increasing_ids_starting_at_run_started(self):
        log = InMemoryRunEventLog()
        await pump_run(
            log,
            "r1",
            _frames_from(("run_started", {"run_id": "r1"}), ("token", {"text": "Hi"}), ("done", {"answer": "Hi"})),
            NeverStop(),
        )

        body = await _collect_tail(log, "r1")

        assert _ids(body) == [1, 2, 3]
        assert [f["type"] for f in _frames(body)] == ["run_started", "token", "done"]

    async def test_pump_skips_heartbeat_comments(self):
        log = InMemoryRunEventLog()

        async def frames():
            yield format_sse("run_started", {"run_id": "r1"})
            yield b": ping\n\n"
            yield format_sse("done", {"answer": "ok"})

        await pump_run(log, "r1", frames(), NeverStop())

        assert [event_type for _, event_type, _ in await log.read_after("r1", 0)] == ["run_started", "done"]

    async def test_reattach_replays_after_cursor_then_tails(self):
        log = InMemoryRunEventLog()
        release = asyncio.Event()

        async def frames():
            yield format_sse("run_started", {"run_id": "r1"})
            yield format_sse("token", {"text": "Restart "})
            await release.wait()
            yield format_sse("token", {"text": "the worker."})
            yield format_sse("done", {"answer": "Restart the worker."})

        producer = asyncio.create_task(pump_run(log, "r1", frames(), NeverStop()))
        while len(await log.read_after("r1", 0)) < 2:
            await asyncio.sleep(0.01)

        tail = asyncio.create_task(_collect_tail(log, "r1", after=1))
        await asyncio.sleep(0.05)
        release.set()
        body = await tail
        await producer

        assert _ids(body) == [2, 3, 4]
        assert "".join(f["payload"]["text"] for f in _frames(body) if f["type"] == "token") == "Restart the worker."

    async def test_producer_without_terminal_frame_ends_with_run_interrupted(self):
        log = InMemoryRunEventLog()

        class Cancelled:
            async def stop_reason(self) -> str | None:
                return "user_cancelled"

        await pump_run(log, "r1", _frames_from(("run_started", {"run_id": "r1"})), Cancelled())

        events = await log.read_after("r1", 0)
        assert events[-1][1:] == ("run_interrupted", {"reason": "user_cancelled"})
        assert await log.is_terminal("r1")


class TestStopSignal:
    async def test_disconnect_within_grace_does_not_cancel(self):
        log = InMemoryRunEventLog()
        await log.touch_subscriber("r1")
        signal = RunStopSignal(log, "r1", grace_seconds=0.3)

        assert await signal.stop_reason() is None

    async def test_disconnect_past_grace_cancels(self):
        log = InMemoryRunEventLog()
        await log.touch_subscriber("r1")
        signal = RunStopSignal(log, "r1", grace_seconds=0.1)
        await asyncio.sleep(0.15)

        assert await signal.stop_reason() == "disconnect_timeout"

    async def test_cancel_request_wins(self):
        log = InMemoryRunEventLog()
        await log.touch_subscriber("r1")
        await log.request_cancel("r1")

        assert await RunStopSignal(log, "r1", grace_seconds=30).stop_reason() == "user_cancelled"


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


class AnswerGraph:
    def invoke(self, _input: dict, config: dict) -> dict:
        config["configurable"]["stream_queue"].put("Restart the payment worker.")
        return {"final_answer": {"answer": "Restart the payment worker.", "confidence": 0.8, "citations": []}}


class TestChatRouteRuns:
    def test_chat_frames_carry_ids_and_run_survives_in_log(self, client, auth_headers, chat_session, run_log):
        with patch("app.api.chat.get_graph", return_value=AnswerGraph()):
            response = client.post(
                "/api/chat",
                json={"message": "Why did checkout fail?", "tenant_id": chat_session.tenant_id, "session_id": chat_session.id},
                headers=auth_headers,
            )

        frames = _frames(response.content)
        run_id = frames[0]["payload"]["run_id"]
        assert _ids(response.content) == list(range(1, len(frames) + 1))
        assert frames[-1]["type"] == "done"
        assert len(asyncio.run(run_log.read_after(run_id, 0))) == len(frames)

    def test_cancel_endpoint_interrupts_run_and_marks_row(
        self, client, auth_headers, db_session, chat_session, run_log
    ):
        run_id, row_id = _assistant_row(db_session, chat_session, status="streaming")

        first = client.post(f"/api/chat/runs/{run_id}/cancel", headers=auth_headers)
        second = client.post(f"/api/chat/runs/{run_id}/cancel", headers=auth_headers)

        assert first.status_code == 202
        assert second.status_code == 202
        assert asyncio.run(run_log.cancel_requested(run_id)) is True

    async def test_cancelled_producer_writes_interrupted_row(self, db_session, chat_session, test_user):
        log = InMemoryRunEventLog()
        run_id = str(uuid.uuid4())
        await log.touch_subscriber(run_id)
        frames = _stream_chat_response(
            agent=EndlessGraph(),
            invoke_input={},
            tenant_names=[],
            db=db_session,
            payload=ChatRequest(message="Why?", tenant_id=chat_session.tenant_id, session_id=chat_session.id),
            current_user={"id": test_user.id, "tenant_ids": [chat_session.tenant_id]},
            attachments_json_str=None,
            stop=RunStopSignal(log, run_id, grace_seconds=30),
            run_id=run_id,
        )
        producer = asyncio.create_task(pump_run(log, run_id, frames, RunStopSignal(log, run_id, grace_seconds=30)))
        await asyncio.sleep(0.3)
        await log.request_cancel(run_id)
        await asyncio.wait_for(producer, timeout=5)

        events = await log.read_after(run_id, 0)
        db_session.expire_all()
        row = db_session.scalar(
            select(ChatMessageDB).where(ChatMessageDB.run_id == run_id, ChatMessageDB.role == "assistant")
        )
        assert events[-1][1:] == ("run_interrupted", {"reason": "user_cancelled"})
        assert row.status == "interrupted"
        assert row.content.startswith("word")
        assert json.loads(row.agent_trace_json)["interrupt_reason"] == "user_cancelled"


class TestReattachEndpoint:
    def test_reattach_replays_live_log(self, client, auth_headers, db_session, chat_session, run_log):
        run_id, _ = _assistant_row(db_session, chat_session, status="streaming")
        for event_type, payload in [
            ("run_started", {"run_id": run_id}),
            ("token", {"text": "Restart "}),
            ("token", {"text": "now."}),
            ("done", {"answer": "Restart now."}),
        ]:
            asyncio.run(run_log.append(run_id, event_type, payload))
        asyncio.run(run_log.mark_terminal(run_id))

        response = client.get(f"/api/chat/runs/{run_id}/events?after=2", headers=auth_headers)

        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache, no-transform"
        assert _ids(response.content) == [3, 4]

    def test_reattach_uses_last_event_id_header(self, client, auth_headers, db_session, chat_session, run_log):
        run_id, _ = _assistant_row(db_session, chat_session, status="streaming")
        for event_type in ["run_started", "token", "token", "done"]:
            asyncio.run(run_log.append(run_id, event_type, {"text": "x"} if event_type == "token" else {}))
        asyncio.run(run_log.mark_terminal(run_id))

        response = client.get(
            f"/api/chat/runs/{run_id}/events", headers={**auth_headers, "Last-Event-ID": "3"}
        )

        assert _ids(response.content) == [4]

    def test_reattach_expired_log_terminal_row_returns_snapshot(
        self, client, auth_headers, db_session, chat_session, run_log
    ):
        run_id, row_id = _assistant_row(db_session, chat_session, status="completed", content="Restart the worker.")

        response = client.get(f"/api/chat/runs/{run_id}/events?after=0", headers=auth_headers)

        frames = _frames(response.content)
        assert [f["type"] for f in frames] == ["snapshot", "done"]
        assert frames[0]["payload"] == {"content": "Restart the worker.", "status": "completed", "citations": []}
        assert frames[1]["payload"]["answer"] == "Restart the worker."
        assert frames[1]["payload"]["assistant_message_id"] == row_id

    def test_reattach_expired_log_interrupted_row_returns_run_interrupted(
        self, client, auth_headers, db_session, chat_session, run_log
    ):
        run_id, _ = _assistant_row(
            db_session, chat_session, status="interrupted", content="Half", trace={"interrupt_reason": "user_cancelled"}
        )

        frames = _frames(client.get(f"/api/chat/runs/{run_id}/events", headers=auth_headers).content)

        assert [f["type"] for f in frames] == ["snapshot", "run_interrupted"]
        assert frames[1]["payload"] == {"reason": "user_cancelled"}

    def test_reattach_orphaned_streaming_row_returns_server_restart(
        self, client, auth_headers, db_session, chat_session, run_log
    ):
        run_id, row_id = _assistant_row(db_session, chat_session, status="streaming", content="Partial")

        frames = _frames(client.get(f"/api/chat/runs/{run_id}/events", headers=auth_headers).content)

        db_session.expire_all()
        row = db_session.get(ChatMessageDB, row_id)
        assert [f["type"] for f in frames] == ["snapshot", "run_interrupted"]
        assert frames[1]["payload"] == {"reason": "server_restart"}
        assert row.status == "interrupted"


def _other_user_headers(db: Session, tenant: Tenant | None) -> dict:
    user = User(email=f"other-{uuid.uuid4().hex[:6]}@example.com", hashed_password=hash_password("pw-123456"))
    if tenant is not None:
        user.tenants.append(tenant)
    db.add(user)
    db.commit()
    token = create_access_token(
        subject=user.email, user_id=user.id, tenant_ids=[tenant.id] if tenant is not None else []
    )
    return {"Authorization": f"Bearer {token}"}


class TestRunAuthorization:
    def test_reattach_foreign_run_404(self, client, db_session, chat_session, test_tenant, run_log):
        run_id, _ = _assistant_row(db_session, chat_session, status="completed", content="x")

        response = client.get(f"/api/chat/runs/{run_id}/events", headers=_other_user_headers(db_session, test_tenant))

        assert response.status_code == 404

    def test_cancel_foreign_run_404(self, client, db_session, chat_session, test_tenant, run_log):
        run_id, _ = _assistant_row(db_session, chat_session, status="streaming")

        response = client.post(f"/api/chat/runs/{run_id}/cancel", headers=_other_user_headers(db_session, test_tenant))

        assert response.status_code == 404
        assert asyncio.run(run_log.cancel_requested(run_id)) is False

    def test_unknown_run_404(self, client, auth_headers, run_log):
        assert client.get(f"/api/chat/runs/{uuid.uuid4()}/events", headers=auth_headers).status_code == 404
        assert client.post(f"/api/chat/runs/{uuid.uuid4()}/cancel", headers=auth_headers).status_code == 404

    def test_reattach_after_tenant_removed_404(self, client, db_session, chat_session, test_user, test_tenant, run_log):
        run_id, _ = _assistant_row(db_session, chat_session, status="completed", content="x")
        token = create_access_token(subject=test_user.email, user_id=test_user.id, tenant_ids=[])
        test_user.tenants.remove(test_tenant)
        db_session.commit()

        response = client.get(f"/api/chat/runs/{run_id}/events", headers={"Authorization": f"Bearer {token}"})

        assert response.status_code == 404


@pytest.mark.redis
@pytest.mark.skipif(not os.environ.get("CONTEXTO_TEST_REDIS_URL"), reason="set CONTEXTO_TEST_REDIS_URL (dev Redis :6380)")
class TestRedisRunEventLog:
    async def test_redis_log_roundtrip(self):
        log = RedisRunEventLog(os.environ["CONTEXTO_TEST_REDIS_URL"], terminal_ttl_seconds=5)
        run_id = f"test-{uuid.uuid4()}"
        assert await log.append(run_id, "run_started", {"run_id": run_id}) == 1
        assert await log.append(run_id, "token", {"text": "a"}) == 2
        await log.touch_subscriber(run_id)
        await log.request_cancel(run_id)
        await log.mark_terminal(run_id)

        assert [(seq, t) for seq, t, _ in await log.read_after(run_id, 1)] == [(2, "token")]
        assert await log.cancel_requested(run_id) is True
        assert await log.is_terminal(run_id) is True
        assert await log.last_subscriber_seen(run_id) is not None
        assert 0 < await log.ttl_seconds(run_id) <= 5
