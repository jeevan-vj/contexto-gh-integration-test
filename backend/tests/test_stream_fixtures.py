"""STREAM-011: provider-shaped chunk transcripts replayed through the real streaming parser.

Each fixture is NDJSON: one `meta` line, then `{"t": "chunk", "text": ..., "ms": ...}` lines.
`meta.source` says whether the transcript came from `scripts/record_llm_stream.py` or was built
from a leak shape seen in the field (see docs/engineering/issues.md).
"""

from __future__ import annotations

import json
import queue
import re
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.agents.synthesis import _invoke_llm_streaming, _parse_streamed_synthesis
from app.security.stream_redactor import StreamRedactor
from tests.streaming_helpers import FakeStreamingLLM, drain_queue

FIXTURES = Path(__file__).parent / "fixtures" / "llm_streams"
EVIDENCE = [{"id": "shop-2201"}, {"id": "checkout-runbook"}]
SETTINGS = MagicMock(llm_provider="ollama", rag_max_citations=4)
ANSWER = (
    "This matches PG-001 connection pool exhaustion. Raise pool_size, enable the PAYMENT_POOL_RETRY_* settings, "
    "and deploy Payment Gateway v3.2.1 or later before reopening checkout."
)


@dataclass(frozen=True)
class Expected:
    visible: str
    citation_ids: list[str]


EXPECTED = {
    "openai_delimited": Expected(ANSWER, ["shop-2201"]),
    "ollama_qwen_json_wrapper": Expected(ANSWER, ["shop-2201", "checkout-runbook"]),
    # Prose without a citations block falls back to the top evidence, like any uncited prose answer.
    "ollama_llama_evidence_echo": Expected(ANSWER, ["shop-2201", "checkout-runbook"]),
    "truncated_delimiter": Expected(ANSWER, ["checkout-runbook"]),
    "pii_split_across_chunks": Expected(
        "Escalate to the on-call lead at jordan.lee@shopmax.example if the pool alarm returns. "
        "The failing order used test card 4111 1111 1111 1111.",
        ["checkout-runbook"],
    ),
}


def _visible(tokens: list[str]) -> str:
    return re.sub(r"\s+", " ", "".join(tokens)).strip()


def _source(path: Path) -> str:
    return json.loads(path.read_text().splitlines()[0])["source"]


RECORDED = sorted(path.stem for path in FIXTURES.glob("*.ndjson") if _source(path) == "recorded")


def test_every_constructed_fixture_has_expectations():
    constructed = [path.stem for path in FIXTURES.glob("*.ndjson") if _source(path) == "constructed"]
    assert sorted(constructed) == sorted(EXPECTED)


def test_at_least_one_fixture_is_recorded_from_a_provider():
    assert RECORDED


@pytest.mark.parametrize("name", RECORDED)
def test_recorded_fixture_streams_exactly_the_saved_answer(name: str):
    """Recorded output varies by run, so these check invariants instead of exact text."""
    token_queue: queue.Queue = queue.Queue()
    content = _invoke_llm_streaming(
        FakeStreamingLLM.from_fixture(FIXTURES / f"{name}.ndjson", speed=0), "system", "user", [], SETTINGS, token_queue
    )
    parsed = _parse_streamed_synthesis(content, EVIDENCE, SETTINGS)
    streamed = "".join(drain_queue(token_queue))

    assert _visible([streamed]) == _visible([parsed.answer])
    assert parsed.answer
    assert "CITATIONS_JSON" not in streamed
    assert "has_sufficient_evidence" not in streamed
    assert set(parsed.citation_ids) <= {item["id"] for item in EVIDENCE}


def test_fixture_lines_follow_the_recording_format():
    for path in FIXTURES.glob("*.ndjson"):
        lines = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        assert lines[0]["t"] == "meta" and lines[0]["source"] in {"recorded", "constructed"}, path.name
        chunks = lines[1:]
        assert chunks and all(line["t"] == "chunk" and isinstance(line["text"], str) for line in chunks), path.name
        assert [line["ms"] for line in chunks] == sorted(line["ms"] for line in chunks), path.name


def test_from_fixture_replays_chunks_in_order():
    llm = FakeStreamingLLM.from_fixture(FIXTURES / "openai_delimited.ndjson", speed=0)
    replayed = "".join(chunk.content for chunk in llm.stream([]))
    assert replayed.startswith("This matches PG-001")
    assert "___CITATIONS_JSON___" in replayed


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_fixture_streams_visible_text_and_parses_citations(name: str):
    expected = EXPECTED[name]
    token_queue: queue.Queue = queue.Queue()

    content = _invoke_llm_streaming(
        FakeStreamingLLM.from_fixture(FIXTURES / f"{name}.ndjson", speed=0), "system", "user", [], SETTINGS, token_queue
    )
    parsed = _parse_streamed_synthesis(content, EVIDENCE, SETTINGS)

    tokens = drain_queue(token_queue)
    assert _visible(tokens) == expected.visible
    assert "CITATIONS_JSON" not in "".join(tokens)
    assert '"source_name"' not in "".join(tokens)
    assert parsed.citation_ids == expected.citation_ids
    assert _visible([parsed.answer]) == expected.visible


def test_pii_split_across_chunks_never_reaches_the_client():
    token_queue: queue.Queue = queue.Queue()
    _invoke_llm_streaming(
        FakeStreamingLLM.from_fixture(FIXTURES / "pii_split_across_chunks.ndjson", speed=0),
        "system",
        "user",
        [],
        SETTINGS,
        token_queue,
    )
    redactor = StreamRedactor([])
    emitted = "".join(redactor.feed(token) for token in drain_queue(token_queue)) + redactor.flush()

    assert "jordan.lee@shopmax.example" not in emitted
    assert "4111 1111 1111 1111" not in emitted
    assert "[REDACTED" in emitted
