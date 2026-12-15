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


def _route(graph: ScriptedGraph, db: Session, request: FakeRequest | None = None):
    return _stream_chat_response(
        agent=graph,
        invoke_input={},
        tenant_names=[],
        db=db,
        payload=ChatRequest(message="Why did checkout fail?", tenant_id=1),
        current_user=PRINCIPAL,
        attachments_json_str=None,
        request=request or FakeRequest(),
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
