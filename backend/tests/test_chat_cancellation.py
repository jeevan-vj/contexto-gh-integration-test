"""STREAM-003: Stop and disconnect stop the graph thread and the provider stream."""

from __future__ import annotations

import queue
import threading
import time
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.orm import Session

from app.agents.graph import _safe_node
from app.agents.stream_events import ChatCancelled, get_cancel_event, raise_if_cancelled
from app.agents.synthesis import _invoke_llm_streaming
from app.api.chat import _stream_chat_response
from app.models.schemas import ChatRequest
from tests.streaming_helpers import FakeRequest, FakeStreamingLLM, collect, drain_queue

STREAM_SETTINGS = MagicMock(llm_provider="ollama")
PRINCIPAL = {"id": 1, "tenant_ids": [1]}


def _cancel_after(event: threading.Event, llm: FakeStreamingLLM, chunks: int) -> threading.Thread:
    def watch() -> None:
        while llm.yielded < chunks:
            time.sleep(0.005)
        event.set()

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    return thread


class TestCancelHelpers:
    def test_get_cancel_event_reads_configurable(self):
        event = threading.Event()

        assert get_cancel_event({"configurable": {"cancel_event": event}}) is event
        assert get_cancel_event(None) is None
        assert get_cancel_event({"configurable": {}}) is None

    def test_raise_if_cancelled(self):
        event = threading.Event()
        config = {"configurable": {"cancel_event": event}}
        raise_if_cancelled(config)
        event.set()

        with pytest.raises(ChatCancelled):
            raise_if_cancelled(config)


class TestStreamingCancel:
    def test_invoke_llm_streaming_stops_on_cancel_event(self):
        llm = FakeStreamingLLM(["word "], delay_s=0.01, endless=True)
        event = threading.Event()
        q: queue.Queue = queue.Queue()
        outcome: dict = {}

        def run() -> None:
            try:
                _invoke_llm_streaming(llm, "s", "u", [], STREAM_SETTINGS, q, cancel_event=event)
            except ChatCancelled:
                outcome["cancelled"] = True

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        _cancel_after(event, llm, 3)
        worker.join(timeout=2.0)

        assert not worker.is_alive()
        assert outcome.get("cancelled") is True
        assert llm.yielded < 10

    def test_invoke_llm_streaming_closes_provider_stream_on_cancel(self):
        llm = FakeStreamingLLM(["word "], delay_s=0.01, endless=True)
        event = threading.Event()
        _cancel_after(event, llm, 2)

        with pytest.raises(ChatCancelled):
            _invoke_llm_streaming(llm, "s", "u", [], STREAM_SETTINGS, queue.Queue(), cancel_event=event)

        assert llm.closed.wait(timeout=1.0)

    def test_no_trailing_text_after_cancel(self):
        llm = FakeStreamingLLM(['{"answer": "partial json'], endless=True, delay_s=0.01)
        event = threading.Event()
        q: queue.Queue = queue.Queue()
        _cancel_after(event, llm, 1)

        with pytest.raises(ChatCancelled):
            _invoke_llm_streaming(llm, "s", "u", [], STREAM_SETTINGS, q, cancel_event=event)

        assert drain_queue(q) == []


class TestSafeNodeCancel:
    def test_safe_node_reraises_chat_cancelled(self):
        def node(_state):
            raise ChatCancelled()

        with patch("app.agents.graph.get_config", return_value={"configurable": {}}):
            with pytest.raises(ChatCancelled):
                _safe_node("synthesis", node)({"message": "q"})

    def test_safe_node_skips_node_when_already_cancelled(self):
        event = threading.Event()
        event.set()
        node = MagicMock(return_value={})

        with patch("app.agents.graph.get_config", return_value={"configurable": {"cancel_event": event}}):
            with pytest.raises(ChatCancelled):
                _safe_node("planner", node)({"message": "q"})

        node.assert_not_called()


class LoopUntilCancelledGraph:
    def __init__(self) -> None:
        self.exited = threading.Event()
        self.saw_cancel = False

    def invoke(self, _input: dict, config: dict) -> dict:
        event = config["configurable"]["cancel_event"]
        q = config["configurable"]["stream_queue"]
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if event.is_set():
                    self.saw_cancel = True
                    raise ChatCancelled()
                q.put("word ")
                time.sleep(0.02)
            return {"final_answer": {"answer": "never", "confidence": 0.1, "citations": []}}
        finally:
            self.exited.set()


def _route(graph, db: Session, request: FakeRequest):
    return _stream_chat_response(
        agent=graph,
        invoke_input={},
        tenant_names=[],
        db=db,
        payload=ChatRequest(message="Why did checkout fail?", tenant_id=1),
        current_user=PRINCIPAL,
        attachments_json_str=None,
        stop=request,
    )


class TestRouteCancel:
    async def test_disconnect_sets_cancel_event_and_thread_exits(self, db_session: Session):
        graph = LoopUntilCancelledGraph()

        await collect(_route(graph, db_session, FakeRequest(disconnect_after_polls=2)))

        assert graph.exited.wait(timeout=2.0)
        assert graph.saw_cancel is True

    async def test_cancelled_turn_sends_no_terminal_frame(self, db_session: Session):
        graph = LoopUntilCancelledGraph()

        frames = await collect(_route(graph, db_session, FakeRequest(disconnect_after_polls=2)))

        assert graph.exited.wait(timeout=2.0)
        assert not any(f["type"] in ("done", "error") for f in frames)

    async def test_graph_raising_chat_cancelled_emits_no_error_frame(self, db_session: Session):
        class CancelledGraph:
            def invoke(self, _input, _config):
                raise ChatCancelled()

        frames = await collect(_route(CancelledGraph(), db_session, FakeRequest()))

        assert not any(f["type"] == "error" for f in frames)
