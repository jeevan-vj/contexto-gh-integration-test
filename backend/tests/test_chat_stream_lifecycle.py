"""STREAM-001: the chat route owns the SSE lifecycle until the graph finishes."""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from unittest.mock import MagicMock

from sqlalchemy.orm import Session

from app.agents.stream_events import emit_agent_step, emit_answer_reset, emit_status
from app.agents.synthesis import _emit_answer_reset_for_retry, _invoke_llm_streaming
from app.api.chat import _stream_chat_response
from app.config import get_settings
from app.models.schemas import ChatRequest
from tests.streaming_helpers import FakeRequest, FakeStreamingLLM, collect, drain_queue

STREAM_SETTINGS = MagicMock(llm_provider="ollama")
PRINCIPAL = {"id": 1, "tenant_ids": [1]}


class ScriptedGraph:
    """Runs a script against the stream queue, then returns a fixed final state."""

    def __init__(self, script: Callable[[queue.Queue], None], final_answer: str) -> None:
        self.script = script
        self.final_answer = final_answer

    def invoke(self, _input: dict, config: dict) -> dict:
        self.script(config["configurable"]["stream_queue"])
        return {"final_answer": {"answer": self.final_answer, "confidence": 0.9, "citations": []}}


def _stream_pass(stream_queue: queue.Queue, chunks: list[str]) -> None:
    _invoke_llm_streaming(FakeStreamingLLM(chunks), "system", "user", [], STREAM_SETTINGS, stream_queue)


def _route(
    graph: ScriptedGraph,
    db: Session,
    request: FakeRequest | None = None,
    tenant_names: list[str] | None = None,
):
    return _stream_chat_response(
        agent=graph,
        invoke_input={},
        tenant_names=tenant_names or [],
        db=db,
        payload=ChatRequest(message="Why did checkout fail?", tenant_id=1),
        current_user=PRINCIPAL,
        attachments_json_str=None,
        stop=request or FakeRequest(),
    )


def _tokens(frames: list[dict]) -> str:
    return "".join(f["payload"]["text"] for f in frames if f["type"] == "token")


class TestRouteOwnsLifecycle:
    async def test_events_after_synthesis_reach_client(self, db_session: Session):
        def script(q: queue.Queue) -> None:
            _stream_pass(q, ["Restart ", "the ", "payment ", "worker."])
            emit_agent_step(q, "verify", "Verification passed", {"faithfulness": 0.9}, step_kind="verification")
            emit_status(q, "mode_router")

        frames = await collect(_route(ScriptedGraph(script, "Restart the payment worker."), db_session))
        types = [f["type"] for f in frames]

        assert _tokens(frames) == "Restart the payment worker."
        verify_index = next(i for i, f in enumerate(frames) if f["type"] == "agent_step")
        router_index = next(
            i for i, f in enumerate(frames) if f["type"] == "status" and f["payload"]["stage"] == "mode_router"
        )
        last_token_index = max(i for i, f in enumerate(frames) if f["type"] == "token")
        assert last_token_index < verify_index < router_index < types.index("done")
        assert types[-1] == "done"

    async def test_verify_retry_emits_answer_reset_then_second_pass_tokens(self, db_session: Session):
        def script(q: queue.Queue) -> None:
            _stream_pass(q, ["First ", "draft."])
            emit_status(q, "verify", "Checking claims against evidence")
            emit_answer_reset(q, 1)
            _stream_pass(q, ["Verified ", "answer."])

        frames = await collect(_route(ScriptedGraph(script, "Verified answer."), db_session))
        types = [f["type"] for f in frames]

        reset_index = types.index("answer_reset")
        assert frames[reset_index]["payload"] == {"reason": "verify_retry", "pass": 1}
        assert _tokens(frames[:reset_index]) == "First draft."
        assert _tokens(frames[reset_index:]) == "Verified answer."
        assert frames[-1]["type"] == "done"
        assert frames[-1]["payload"]["answer"] == "Verified answer."

    async def test_done_answer_revised_true_when_final_differs(self, db_session: Session):
        def script(q: queue.Queue) -> None:
            _stream_pass(q, ["Restart the worker. ", "Also rotate the API key."])

        frames = await collect(_route(ScriptedGraph(script, "Restart the worker."), db_session))

        assert frames[-1]["type"] == "done"
        assert frames[-1]["payload"]["answer_revised"] is True

    async def test_done_answer_revised_false_when_same(self, db_session: Session):
        def script(q: queue.Queue) -> None:
            _stream_pass(q, ["Restart  the\n", "worker."])

        frames = await collect(_route(ScriptedGraph(script, "Restart the worker."), db_session))

        assert frames[-1]["type"] == "done"
        assert frames[-1]["payload"]["answer_revised"] is False

    async def test_disconnect_detected_while_graph_finishes_after_tokens(self, db_session: Session):
        release = threading.Event()

        def script(q: queue.Queue) -> None:
            _stream_pass(q, ["Restart ", "the ", "worker."])
            release.wait(timeout=5)

        start = time.monotonic()
        try:
            frames = await collect(
                _route(ScriptedGraph(script, "Restart the worker."), db_session, FakeRequest(disconnect_after_polls=5))
            )
        finally:
            release.set()

        assert time.monotonic() - start < 2.5
        assert "done" not in [f["type"] for f in frames]

    async def test_graph_exception_after_tokens_emits_stream_failed(self, db_session: Session):
        def script(q: queue.Queue) -> None:
            _stream_pass(q, ["Partial ", "answer."])
            raise RuntimeError("verify blew up")

        frames = await collect(_route(ScriptedGraph(script, "unused"), db_session))

        assert frames[-1]["type"] == "error"
        assert frames[-1]["payload"]["code"] == "STREAM_FAILED"


class TestHeartbeat:
    async def test_heartbeat_sent_during_silent_synthesis(self, db_session: Session, monkeypatch):
        monkeypatch.setattr(get_settings(), "chat_sse_heartbeat_seconds", 0.2)

        def script(q: queue.Queue) -> None:
            time.sleep(1.3)
            _stream_pass(q, ["Restart the worker."])

        frames = await collect(_route(ScriptedGraph(script, "Restart the worker."), db_session))
        pings = [f for f in frames if f["comment"] == "ping"]
        done_index = [f["type"] for f in frames].index("done")

        assert len(pings) >= 2
        assert all(frames.index(p) < done_index for p in pings)

    async def test_no_heartbeat_when_frames_flow(self, db_session: Session, monkeypatch):
        monkeypatch.setattr(get_settings(), "chat_sse_heartbeat_seconds", 5.0)

        def script(q: queue.Queue) -> None:
            _stream_pass(q, ["Restart the worker."])

        frames = await collect(_route(ScriptedGraph(script, "Restart the worker."), db_session))

        assert not any(f["comment"] == "ping" for f in frames)


class BacklogGraph:
    """Enqueues every item before the route reads, so the route sees a backlog."""

    def __init__(self, items: list, final_answer: str) -> None:
        self.items = items
        self.final_answer = final_answer

    def invoke(self, _input: dict, config: dict) -> dict:
        q = config["configurable"]["stream_queue"]
        for item in self.items:
            q.put(item)
        time.sleep(0.6)
        return {"final_answer": {"answer": self.final_answer, "confidence": 0.9, "citations": []}}


class TestTokenCoalescing:
    async def test_backlogged_tokens_merge_into_one_frame(self, db_session: Session):
        words = [f"w{i} " for i in range(50)]
        frames = await collect(_route(BacklogGraph(words, "".join(words).strip()), db_session))
        token_frames = [f for f in frames if f["type"] == "token"]

        assert _tokens(frames) == "".join(words)
        assert len(token_frames) <= 2

    async def test_merge_preserves_order_with_agent_step_between_tokens(self, db_session: Session):
        items = [
            "Restart the worker. ",
            {"event": "agent_step", "step": "verify", "detail": "ok", "data": None, "mode": None, "step_kind": None},
            "Then drain the queue.",
        ]
        frames = await collect(_route(BacklogGraph(items, "Restart the worker. Then drain the queue."), db_session))
        sequence = [(f["type"], f["payload"].get("text")) for f in frames if f["type"] in ("token", "agent_step")]

        assert sequence == [("token", "Restart the worker. "), ("agent_step", None), ("token", "Then drain the queue.")]

    async def test_merge_respects_cap(self, db_session: Session):
        words = ["word " * 100] * 10
        frames = await collect(_route(BacklogGraph(words, "".join(words).strip()), db_session))
        token_frames = [f for f in frames if f["type"] == "token"]

        assert _tokens(frames) == "".join(words)
        assert len(token_frames) >= 3
        assert all(len(f["payload"]["text"]) <= 2048 for f in token_frames)


class TestStreamRedaction:
    async def test_stream_tokens_are_redacted(self, db_session: Session):
        def script(q: queue.Queue) -> None:
            _stream_pass(q, ["Email jane", ".doe@shop", "max.com now. ", "Harbour ", "Bank had the same outage."])

        final = "Email [REDACTED] now. [REDACTED_TENANT] had the same outage."
        frames = await collect(
            _route(ScriptedGraph(script, final), db_session, tenant_names=["Harbour Bank"])
        )
        token_frames = [f["payload"]["text"] for f in frames if f["type"] == "token"]

        assert not any("@" in t or "jane" in t or "Harbour" in t for t in token_frames)
        assert _tokens(frames) == "Email [REDACTED] now. [REDACTED_TENANT] had the same outage."
        assert frames[-1]["payload"]["answer_revised"] is False

    async def test_answer_reset_discards_held_back_text(self, db_session: Session):
        def script(q: queue.Queue) -> None:
            _stream_pass(q, ["Draft answer that ends with a held back tail"])
            emit_answer_reset(q, 1)
            _stream_pass(q, ["Verified answer."])

        frames = await collect(_route(ScriptedGraph(script, "Verified answer."), db_session))
        reset_index = [f["type"] for f in frames].index("answer_reset")

        assert _tokens(frames[reset_index:]) == "Verified answer."
        assert "held back tail" not in _tokens(frames)


class TestSynthesisAnswerReset:
    def test_no_reset_on_first_pass(self):
        q: queue.Queue = queue.Queue()
        _emit_answer_reset_for_retry({"verify_pass": 0}, q)
        assert drain_queue(q) == []

    def test_reset_on_retry_pass(self):
        q: queue.Queue = queue.Queue()
        _emit_answer_reset_for_retry({"verify_pass": 2}, q)
        assert drain_queue(q) == [{"event": "answer_reset", "reason": "verify_retry", "pass": 2}]

    def test_no_reset_without_queue(self):
        _emit_answer_reset_for_retry({"verify_pass": 1}, None)
