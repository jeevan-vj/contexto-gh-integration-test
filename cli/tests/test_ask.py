from __future__ import annotations

import json

import httpx
import pytest
import respx
from httpx import Request, Response
from typer.testing import CliRunner

from contexto_cli.config import AppConfig, ProfileConfig, save_config
from contexto_cli.main import app, normalize_argv


runner = CliRunner()


def _sse(*events: dict) -> str:
    return "".join(f"data: {json.dumps(event)}\n\n" for event in events)


@pytest.mark.parametrize("option", ["--json", "--no-stream"])
@pytest.mark.parametrize("draft", ["draft", ""])
@respx.mock
def test_buffered_ask_uses_final_answer(monkeypatch, option, draft):
    monkeypatch.setenv("CONTEXTO_API_KEY", "ctxo_test")
    events = _sse(
        {"type": "token", "payload": {"text": draft}},
        {"type": "citation", "payload": {"source_name": "incident.md"}},
        {"type": "done", "payload": {"answer": "Final finding"}},
    )
    respx.post("http://localhost:8000/api/chat").mock(return_value=Response(200, text=events))
    result = runner.invoke(app, ["ask", option], input="What fixed it?")
    assert result.exit_code == 0
    if option == "--json":
        payload = json.loads(result.stdout)
        assert payload["answer"] == "Final finding"
        assert payload["citations"] == [{"source_name": "incident.md"}]
    else:
        assert result.stdout.strip() == "Final finding"


@pytest.mark.parametrize("end", ["", _sse({"type": "done", "payload": {"answer": ""}})])
@respx.mock
def test_ask_rejects_missing_or_empty_final_answer(monkeypatch, end):
    monkeypatch.setenv("CONTEXTO_API_KEY", "ctxo_test")
    events = _sse({"type": "token", "payload": {"text": "draft"}}) + end
    respx.post("http://localhost:8000/api/chat").mock(return_value=Response(200, text=events))
    result = runner.invoke(app, ["ask", "--json", "What fixed it?"])
    assert result.exit_code != 0
    assert result.stdout == ""


@respx.mock
def test_ask_stream_parses_tokens_and_citations_and_keeps_status_off_stdout():
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(api_key="ctxo_key", tenant_id=1)},
        )
    )
    stream_payload = _sse(
        {"type": "status", "payload": {"message": "Retrieving"}},
        {"type": "token", "payload": {"text": "Hello "}},
        {"type": "token", "payload": {"text": "world"}},
        {"type": "citation", "payload": {"source_name": "doc.md", "source_type": "document"}},
        {"type": "done", "payload": {"agent_mode": "pipeline"}},
    )
    respx.post("http://localhost:8000/api/chat").mock(return_value=Response(200, text=stream_payload))

    result = runner.invoke(app, ["ask", "what happened?"])
    assert result.exit_code == 0
    assert "Hello world" in result.output
    assert "status: Retrieving" in result.output
    assert "Sources:" in result.output


@respx.mock
def test_ask_non_stream_prints_full_answer_once():
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(api_key="ctxo_key", tenant_id=1)},
        )
    )
    stream_payload = _sse(
        {"type": "token", "payload": {"text": "One "}},
        {"type": "token", "payload": {"text": "answer"}},
        {"type": "done", "payload": {"agent_mode": "pipeline"}},
    )
    respx.post("http://localhost:8000/api/chat").mock(return_value=Response(200, text=stream_payload))

    result = runner.invoke(app, ["ask", "question", "--no-stream"])
    assert result.exit_code == 0
    assert "One answer" in result.output


@respx.mock
def test_ask_json_output_contains_citations_mode_and_summary():
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(api_key="ctxo_key", tenant_id=3, project_id=8)},
        )
    )
    stream_payload = _sse(
        {"type": "token", "payload": {"text": "Done"}},
        {"type": "citation", "payload": {"source_name": "kb.md", "source_type": "document"}},
        {"type": "done", "payload": {"agent_mode": "triage", "mode_summary": {"next": "ask logs"}}},
    )
    respx.post("http://localhost:8000/api/chat").mock(return_value=Response(200, text=stream_payload))

    result = runner.invoke(app, ["ask", "question", "--json", "-m", "triage"])
    assert result.exit_code == 0
    payload = json.loads(result.output.strip())
    assert payload["answer"] == "Done"
    assert payload["agent_mode"] == "triage"
    assert payload["citations"][0]["source_name"] == "kb.md"
    assert payload["mode_summary"]["next"] == "ask logs"


@respx.mock
def test_ask_sends_agent_mode_in_request():
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(api_key="ctxo_key", tenant_id=1)},
        )
    )

    captured: dict = {}

    def handler(request: Request) -> Response:
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return Response(200, text=_sse({"type": "done", "payload": {"agent_mode": "triage"}}))

    respx.post("http://localhost:8000/api/chat").mock(side_effect=handler)
    result = runner.invoke(app, ["ask", "question", "-m", "triage"])
    assert result.exit_code == 0
    assert captured["body"]["agent_mode"] == "triage"


def test_normalize_argv_routes_positional_to_ask():
    assert normalize_argv(["incident timeline?"]) == ["ask", "incident timeline?"]
    assert normalize_argv(["ask", "incident timeline?"]) == ["ask", "incident timeline?"]


@respx.mock
def test_ask_reads_query_from_stdin_when_missing_arg():
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(api_key="ctxo_key", tenant_id=1)},
        )
    )
    captured: dict = {}

    def handler(request: Request) -> Response:
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return Response(200, text=_sse({"type": "done", "payload": {"agent_mode": "pipeline"}}))

    respx.post("http://localhost:8000/api/chat").mock(side_effect=handler)
    result = runner.invoke(app, ["ask"], input="piped query")
    assert result.exit_code == 0
    assert captured["body"]["message"] == "piped query"


def test_ask_missing_auth_returns_usage_error():
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(api_key="", token="", tenant_id=1)},
        )
    )
    result = runner.invoke(app, ["ask", "question"])
    assert result.exit_code == 2
    assert "No auth configured" in result.output


@respx.mock
def test_ask_error_event_returns_non_zero():
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(api_key="ctxo_key", tenant_id=1)},
        )
    )
    respx.post("http://localhost:8000/api/chat").mock(
        return_value=Response(
            200,
            text=_sse({"type": "error", "payload": {"message": "STREAM_FAILED"}}),
        )
    )

    result = runner.invoke(app, ["ask", "question"])
    assert result.exit_code != 0
    assert "STREAM_FAILED" in result.output


def test_ask_keyboard_interrupt_path(monkeypatch):
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(api_key="ctxo_key", tenant_id=1)},
        )
    )

    class FakeStream:
        def __enter__(self):
            raise KeyboardInterrupt()

        def __exit__(self, exc_type, exc, tb):
            return False

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return FakeStream()

    monkeypatch.setattr("contexto_cli.main.create_client", lambda base_url: FakeClient())
    result = runner.invoke(app, ["ask", "question"])
    assert result.exit_code != 0
    assert "request cancelled" in result.output


def _interrupted_client(lines: list[str], posts: list[tuple[str, dict]], *, cancel_error: Exception | None = None):
    class FakeResponse:
        status_code = 200

        def iter_lines(self):
            yield from lines
            raise KeyboardInterrupt()

    class FakeStream:
        def __enter__(self):
            return FakeResponse()

        def __exit__(self, exc_type, exc, tb):
            return False

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return FakeStream()

        def post(self, url, **kwargs):
            posts.append((url, kwargs.get("headers") or {}))
            if cancel_error is not None:
                raise cancel_error
            return Response(202, json={"status": "cancelling"})

    return FakeClient()


def _save_key_profile() -> None:
    save_config(
        AppConfig(
            base_url="http://localhost:8000",
            active_profile="default",
            profiles={"default": ProfileConfig(api_key="ctxo_key", tenant_id=1)},
        )
    )


def test_ask_ctrl_c_cancels_the_server_run(monkeypatch):
    _save_key_profile()
    posts: list[tuple[str, dict]] = []
    started = _sse({"type": "run_started", "payload": {"run_id": "run-1", "user_message_id": 1, "assistant_message_id": 2}})
    lines = ["id: 1", *started.splitlines()]
    monkeypatch.setattr("contexto_cli.main.create_client", lambda base_url: _interrupted_client(lines, posts))

    result = runner.invoke(app, ["ask", "question"])

    assert result.exit_code != 0
    assert "request cancelled" in result.output
    assert [url for url, _ in posts] == ["/api/chat/runs/run-1/cancel"]
    assert posts[0][1] == {"Authorization": "Bearer ctxo_key"}


def test_ask_ctrl_c_before_run_started_sends_no_cancel(monkeypatch):
    _save_key_profile()
    posts: list[tuple[str, dict]] = []
    monkeypatch.setattr("contexto_cli.main.create_client", lambda base_url: _interrupted_client([], posts))

    result = runner.invoke(app, ["ask", "question"])

    assert result.exit_code != 0
    assert posts == []


def test_ask_ctrl_c_still_exits_when_cancel_fails(monkeypatch):
    _save_key_profile()
    posts: list[tuple[str, dict]] = []
    started = _sse({"type": "run_started", "payload": {"run_id": "run-2"}})
    client = _interrupted_client(started.splitlines(), posts, cancel_error=httpx.ConnectError("refused"))
    monkeypatch.setattr("contexto_cli.main.create_client", lambda base_url: client)

    result = runner.invoke(app, ["ask", "question"])

    assert result.exit_code != 0
    assert "request cancelled" in result.output
    assert len(posts) == 1
