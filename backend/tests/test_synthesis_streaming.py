"""Tests for synthesis streaming format detection and token filtering."""

import json
from queue import Queue
from unittest.mock import MagicMock

from app.agents.synthesis import (
    CITATIONS_JSON_DELIMITER,
    _detect_synthesis_stream_format,
    _extract_answer_from_json_response,
    _invoke_llm_streaming,
    _streamable_synthesis_delta,
)


class TestSynthesisStreamFormat:
    def test_pending_for_empty(self):
        assert _detect_synthesis_stream_format("") == "pending"

    def test_text_for_prose_start(self):
        assert _detect_synthesis_stream_format("Based on the evidence") == "text"

    def test_json_when_answer_key_present(self):
        payload = '{"answer": "Hello", "confidence": 0.5}'
        assert _detect_synthesis_stream_format(payload) == "json"

    def test_delimited_when_marker_present(self):
        text = f"Answer text\n{CITATIONS_JSON_DELIMITER}\n{{\"citation_ids\": []}}"
        assert _detect_synthesis_stream_format(text) == "delimited"

    def test_streamable_delta_stops_at_delimiter(self):
        full = f"Hello world\n{CITATIONS_JSON_DELIMITER}\n{{\"citation_ids\": []}}"
        assert _streamable_synthesis_delta(full, 0, "delimited") == "Hello world\n"

    def test_streamable_delta_empty_for_json(self):
        assert _streamable_synthesis_delta('{"answer": "Hi"}', 0, "json") == ""


class TestExtractAnswerFromJsonResponse:
    def test_extracts_answer_field(self):
        payload = {
            "answer": "Line one\\n\\n**Bold**",
            "confidence": 0.6,
            "citation_ids": ["id-1"],
            "has_sufficient_evidence": False,
        }
        text = json.dumps(payload)
        answer = _extract_answer_from_json_response(text)
        assert "Line one" in answer
        assert "**Bold**" in answer

    def test_extracts_answer_when_json_string_contains_fenced_code(self):
        payload = {
            "answer": "Use this fix:\n\n```python\nresult = process_once(key)\n```",
            "confidence": 0.9,
            "citation_ids": ["id-1"],
            "has_sufficient_evidence": True,
        }

        answer = _extract_answer_from_json_response(json.dumps(payload))

        assert "Use this fix:" in answer
        assert "result = process_once(key)" in answer


class TestInvokeLlmStreaming:
    def test_json_response_streams_answer_only(self):
        payload = {
            "answer": "Formatted answer for the user.",
            "confidence": 0.6,
            "citation_ids": ["chunk-1"],
            "has_sufficient_evidence": False,
            "clarification_question": "Which product?",
        }
        llm = MagicMock()
        llm.stream.return_value = [MagicMock(content=json.dumps(payload))]

        token_queue: Queue = Queue()
        settings = MagicMock(llm_provider="ollama")
        content = _invoke_llm_streaming(llm, "prompt", [], settings, token_queue)

        tokens: list[str] = []
        while True:
            item = token_queue.get()
            if item is None:
                break
            tokens.append(item)

        assert content == json.dumps(payload)
        assert tokens == ["Formatted answer for the user."]

    def test_delimited_response_streams_answer_before_marker(self):
        answer = "Streaming answer text"
        tail = json.dumps({"citation_ids": ["a"], "confidence": 0.8})
        full = f"{answer}\n{CITATIONS_JSON_DELIMITER}\n{tail}"

        llm = MagicMock()
        llm.stream.return_value = [
            MagicMock(content=answer[:10]),
            MagicMock(content=answer[10:] + f"\n{CITATIONS_JSON_DELIMITER}\n"),
            MagicMock(content=tail),
        ]

        token_queue: Queue = Queue()
        settings = MagicMock(llm_provider="ollama")
        _invoke_llm_streaming(llm, "prompt", [], settings, token_queue)

        tokens: list[str] = []
        while True:
            item = token_queue.get()
            if item is None:
                break
            tokens.append(item)

        assert "".join(tokens) == f"{answer}\n"
