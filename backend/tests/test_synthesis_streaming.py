"""Tests for synthesis streaming format detection and token filtering."""

import json
from queue import Queue
from unittest.mock import MagicMock

from app.agents.synthesis import (
    CITATIONS_JSON_DELIMITER,
    _clean_answer_text,
    _detect_synthesis_stream_format,
    _extract_answer_from_json_response,
    _invoke_llm_streaming,
    _parse_streaming_response,
    _parse_synthesis_response,
    _streamable_synthesis_delta,
)
from tests.streaming_helpers import drain_queue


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
    def test_invoke_llm_streaming_does_not_emit_end_sentinel(self):
        llm = MagicMock()
        llm.stream.return_value = [MagicMock(content="Restart the worker.")]

        token_queue: Queue = Queue()
        _invoke_llm_streaming(llm, "system", "user", [], MagicMock(llm_provider="ollama"), token_queue)

        items = drain_queue(token_queue)
        assert None not in items
        assert "".join(items) == "Restart the worker."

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
        content = _invoke_llm_streaming(llm, "system", "user", [], settings, token_queue)

        tokens: list[str] = drain_queue(token_queue)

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
        content = _invoke_llm_streaming(llm, "system", "user", [], settings, token_queue)

        tokens: list[str] = drain_queue(token_queue)

        assert content == full
        assert "".join(tokens) == f"{answer}\n"

    def test_truncated_delimiter_is_not_streamed(self):
        answer = "Deploy Alliance Access 7.2.4 before any channel increase."
        marker = "___CITATIONS_JSON"
        tail = json.dumps({"citation_ids": ["a"], "confidence": 0.8, "has_sufficient_evidence": True})

        llm = MagicMock()
        llm.stream.return_value = [
            MagicMock(content=answer + "\n"),
            MagicMock(content=marker + "\n" + tail),
        ]

        token_queue: Queue = Queue()
        settings = MagicMock(llm_provider="ollama")
        content = _invoke_llm_streaming(llm, "system", "user", [], settings, token_queue)

        tokens: list[str] = drain_queue(token_queue)

        visible = "".join(tokens)
        assert "7.2.4" in visible
        assert "CITATIONS_JSON" not in visible
        parsed = _parse_streaming_response(
            content,
            [{"id": "a"}],
            MagicMock(rag_max_citations=4),
        )
        assert parsed is not None
        assert "7.2.4" in parsed.answer
        assert "CITATIONS_JSON" not in parsed.answer
        assert parsed.has_sufficient_evidence is True

    def test_truncated_delimiter_keeps_prose_when_json_answer_is_empty(self):
        answer = (
            "Deploy Alliance Access 7.2.4 before raising MAX_CHANNELS. "
            "Then set MAX_CHANNELS=80 and ACK_WAIT_SECONDS=45."
        )
        content = answer + "\n___CITATIONS_JSON\n" + json.dumps(
            {"answer": "", "citation_ids": ["cab"], "confidence": 0.4, "has_sufficient_evidence": False}
        )
        parsed = _parse_streaming_response(content, [{"id": "cab"}], MagicMock(rag_max_citations=4))
        assert parsed is not None
        assert "ACK_WAIT_SECONDS=45" in parsed.answer
        assert "don't have enough information" not in parsed.answer.lower()
        assert parsed.has_sufficient_evidence is True
        assert parsed.citation_ids == ["cab"]


class TestParseEvidenceEchoWithoutMarker:
    def test_echoed_evidence_object_is_not_taken_as_the_answer_envelope(self):
        prose = "Raise pool_size and enable PAYMENT_POOL_RETRY_* before reopening checkout after the PG-001 fix."
        content = prose + "\n\nEvidence:\n" + json.dumps(
            [{"id": "shop-2201", "source_name": "tickets/SHOP-2201.md", "snippet": "pool_size"}], indent=2
        )

        parsed = _parse_synthesis_response(content, [{"id": "shop-2201"}], MagicMock(rag_max_citations=4))

        assert parsed.answer == prose


class TestCleanAnswerTextEvidenceEcho:
    def test_strips_evidence_heading_and_json_array(self):
        answer = (
            "This is a technical support project for an e-commerce platform.\n\n"
            "Evidence:\n"
            '[\n'
            '  {\n'
            '    "id": "abc",\n'
            '    "source_name": "kt-session-checkout-flow.md",\n'
            '    "source_type": "document",\n'
            '    "snippet": "Knowledge Transfer",\n'
            '    "source_url": "/api/documents/1/1/kt.md"\n'
            "  }\n"
            "]"
        )
        cleaned = _clean_answer_text(answer)
        assert cleaned == "This is a technical support project for an e-commerce platform."
        assert "Evidence" not in cleaned
        assert "source_name" not in cleaned

    def test_strips_bold_evidence_heading(self):
        answer = "Short answer.\n\n**Evidence:**\n" + json.dumps(
            [{"id": "1", "source_name": "a.md", "snippet": "x"}]
        )
        cleaned = _clean_answer_text(answer)
        assert cleaned == "Short answer."

    def test_strips_trailing_evidence_json_without_heading(self):
        payload = json.dumps(
            [
                {
                    "id": "chunk-1",
                    "source_name": "payment_gateway.py",
                    "source_type": "source_code",
                    "snippet": "class PaymentGateway:",
                }
            ]
        )
        answer = f"The gateway handles charges.\n\n{payload}"
        cleaned = _clean_answer_text(answer)
        assert cleaned == "The gateway handles charges."

    def test_keeps_legitimate_evidence_wording(self):
        answer = "Based on the evidence in the KB, checkout uses Stripe."
        assert _clean_answer_text(answer) == answer


class TestInvokeLlmStreamingEvidenceEcho:
    def test_text_response_does_not_stream_echoed_evidence(self):
        prose = "This project covers payment gateway support."
        evidence_tail = (
            "\n\nEvidence:\n"
            + json.dumps(
                [
                    {
                        "id": "x",
                        "source_name": "kt.md",
                        "source_type": "document",
                        "snippet": "KT session",
                    }
                ],
                indent=2,
            )
        )
        full = prose + evidence_tail

        llm = MagicMock()
        llm.stream.return_value = [
            MagicMock(content=prose),
            MagicMock(content=evidence_tail),
        ]

        token_queue: Queue = Queue()
        settings = MagicMock(llm_provider="ollama")
        content = _invoke_llm_streaming(llm, "system", "user", [], settings, token_queue)

        tokens: list[str] = drain_queue(token_queue)

        streamed = "".join(tokens)
        assert content == full
        assert streamed.strip() == prose
        assert "Evidence" not in streamed
        assert "source_name" not in streamed


class TestInvokeLlmStreamingMetaFieldLine:
    """qwen3.5 on Ollama writes `**has_sufficient_evidence:** false` as prose before the delimiter."""

    def _stream(self, chunks: list[str]) -> tuple[str, str]:
        llm = MagicMock()
        llm.stream.return_value = [MagicMock(content=chunk) for chunk in chunks]
        token_queue: Queue = Queue()
        content = _invoke_llm_streaming(llm, "system", "user", [], MagicMock(llm_provider="ollama"), token_queue)
        return content, "".join(drain_queue(token_queue))

    def test_meta_field_line_split_across_chunks_is_not_streamed(self):
        prose = "**Escalation contacts**\n\nThe evidence does not record escalation contacts."
        tail = json.dumps({"citation_ids": ["a"], "confidence": 0.4})
        content, streamed = self._stream(
            [prose, "\n\n**has_suff", "icient_evidence:** false\n", f"{CITATIONS_JSON_DELIMITER}\n{tail}"]
        )

        assert "has_sufficient" not in streamed
        assert "has_suff" not in streamed
        assert " ".join(streamed.split()) == " ".join(_clean_answer_text(prose).split())
        assert content.startswith(prose)

    def test_streamed_text_matches_saved_answer_so_it_is_not_flagged_revised(self):
        prose = "Restore NTP on the IdP, then set SAML_CLOCK_SKEW_SECONDS=120 on the portal."
        content, streamed = self._stream([prose, "\n\nConfidence: 0.8\n", "Citation IDs: a, b\n"])

        parsed = _parse_synthesis_response(content, [{"id": "a"}], MagicMock(rag_max_citations=5))

        assert " ".join(streamed.split()) == " ".join(parsed.answer.split())

    def test_prose_line_that_starts_like_a_field_still_streams(self):
        prose = "Confidence in the fix is high because SSO success stayed above 99.5%."
        _content, streamed = self._stream(["Con", "fidence in the fix", prose[len("Confidence in the fix") :]])

        assert streamed == prose
