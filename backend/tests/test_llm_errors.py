"""STREAM-006: provider failures map to stable, user-safe chat error codes."""

from __future__ import annotations

from unittest.mock import patch

from sqlalchemy.orm import Session

from app.agents.graph import _safe_node
from app.api.chat import _stream_chat_response
from app.llm.errors import classify_llm_error
from app.models.schemas import ChatRequest
from tests.streaming_helpers import FakeRequest, collect


def _named(name: str, message: str = "", **attrs) -> Exception:
    exc = type(name, (Exception,), {})(message)
    for key, value in attrs.items():
        setattr(exc, key, value)
    return exc


class _Response:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code


class TestClassifyLlmError:
    def test_classify_openai_insufficient_quota(self):
        info = classify_llm_error(_named("RateLimitError", "Error code: 429 insufficient_quota", status_code=429))

        assert info.code == "PROVIDER_QUOTA"
        assert info.retryable is False

    def test_classify_auth_by_status(self):
        assert classify_llm_error(_named("APIStatusError", "bad key", status_code=401)).code == "PROVIDER_AUTH"
        assert classify_llm_error(_named("HTTPStatusError", "nope", response=_Response(403))).code == "PROVIDER_AUTH"
        assert classify_llm_error(_named("AuthenticationError")).retryable is False

    def test_classify_rate_limit(self):
        info = classify_llm_error(_named("RateLimitError", "slow down", status_code=429))

        assert info.code == "PROVIDER_RATE_LIMITED"
        assert info.retryable is True

    def test_classify_timeout_by_name(self):
        assert classify_llm_error(_named("ReadTimeout")).code == "PROVIDER_TIMEOUT"
        assert classify_llm_error(_named("APITimeoutError")).code == "PROVIDER_TIMEOUT"
        assert classify_llm_error(TimeoutError()).code == "PROVIDER_TIMEOUT"

    def test_classify_bedrock_throttling(self):
        exc = _named("ClientError", "throttled", response={"Error": {"Code": "ThrottlingException"}})

        assert classify_llm_error(exc).code == "PROVIDER_RATE_LIMITED"

    def test_classify_unavailable(self):
        assert classify_llm_error(_named("ConnectError", "connection refused")).code == "PROVIDER_UNAVAILABLE"
        assert classify_llm_error(ConnectionRefusedError()).code == "PROVIDER_UNAVAILABLE"
        assert classify_llm_error(_named("APIStatusError", "x", status_code=503)).code == "PROVIDER_UNAVAILABLE"

    def test_classify_model_unavailable(self):
        exc = _named("ResponseError", "model 'qwen9' not found, try pulling it first", status_code=404)

        assert classify_llm_error(exc).code == "PROVIDER_MODEL_UNAVAILABLE"

    def test_classify_unknown_is_generic(self):
        info = classify_llm_error(ValueError("bad json"))

        assert info.code == "PIPELINE_ERROR"
        assert info.retryable is True

    def test_messages_never_echo_exception_text(self):
        for exc in (
            _named("AuthenticationError", "Incorrect API key provided: sk-secret-123"),
            _named("RateLimitError", "https://api.openai.com/v1 sk-secret-123", status_code=429),
            ValueError("sk-secret-123"),
        ):
            assert "sk-secret" not in classify_llm_error(exc).message


class TestSafeNodeErrorDetail:
    def test_safe_node_stores_classification(self):
        def node(_state):
            raise _named("RateLimitError", "slow down", status_code=429)

        with patch("app.agents.graph.get_config", return_value={"configurable": {}}):
            state = _safe_node("synthesis", node)({"message": "q"})

        assert state["error_node"] == "synthesis"
        assert state["error_detail"]["code"] == "PROVIDER_RATE_LIMITED"
        assert state["error_detail"]["retryable"] is True


def _route(graph, db: Session):
    return _stream_chat_response(
        agent=graph,
        invoke_input={},
        tenant_names=[],
        db=db,
        payload=ChatRequest(message="Why did checkout fail?", tenant_id=1),
        current_user={"id": 1, "tenant_ids": [1]},
        attachments_json_str=None,
        stop=FakeRequest(),
    )


class TestRouteErrorFrames:
    async def test_pipeline_error_uses_classified_code_and_retryable(self, db_session: Session):
        class ErrorNodeGraph:
            def invoke(self, _input, _config):
                return {
                    "error_node": "synthesis",
                    "error_detail": classify_llm_error(_named("AuthenticationError")).as_dict(),
                    "final_answer": {},
                }

        frames = await collect(_route(ErrorNodeGraph(), db_session))

        assert frames[-1]["type"] == "error"
        assert frames[-1]["payload"]["code"] == "PROVIDER_AUTH"
        assert frames[-1]["payload"]["retryable"] is False

    async def test_pipeline_error_without_detail_is_generic(self, db_session: Session):
        class ErrorNodeGraph:
            def invoke(self, _input, _config):
                return {"error_node": "retrieve", "final_answer": {}}

        frames = await collect(_route(ErrorNodeGraph(), db_session))

        assert frames[-1]["payload"]["code"] == "PIPELINE_ERROR"
        assert frames[-1]["payload"]["retryable"] is True

    async def test_graph_exception_is_classified(self, db_session: Session):
        class RaisingGraph:
            def invoke(self, _input, config):
                config["configurable"]["stream_queue"].put("partial ")
                raise _named("APITimeoutError", "Request timed out sk-secret-123 https://api.openai.com")

        frames = await collect(_route(RaisingGraph(), db_session))
        error = frames[-1]

        assert error["type"] == "error"
        assert error["payload"]["code"] == "PROVIDER_TIMEOUT"
        assert error["payload"]["retryable"] is True
        assert "sk-secret" not in error["payload"]["message"]
        assert "openai.com" not in error["payload"]["message"]
