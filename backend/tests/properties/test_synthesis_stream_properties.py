"""Streamed answer text must not depend on where the provider splits its chunks."""

import json
import string
from queue import Queue
from unittest.mock import MagicMock

from hypothesis import assume, given
from hypothesis import strategies as st

from app.agents.synthesis import (
    CITATIONS_JSON_DELIMITER,
    _extract_answer_from_json_response,
    _invoke_llm_streaming,
)
from tests.streaming_helpers import drain_queue

answer_text = st.text(alphabet=string.ascii_letters + string.digits + " .,_-:\n", min_size=1, max_size=120).filter(
    lambda s: s.strip() and "evidence" not in s.lower() and "CITATIONS_JSON" not in s
)


def _split(text: str, cuts: list[int]) -> list[str]:
    points = sorted({c % (len(text) + 1) for c in cuts} | {0, len(text)})
    return [text[a:b] for a, b in zip(points, points[1:]) if b > a]


def _stream(chunks: list[str]) -> tuple[str, str]:
    llm = MagicMock()
    llm.stream.return_value = [MagicMock(content=c) for c in chunks]
    queue: Queue = Queue()
    content = _invoke_llm_streaming(llm, "system", "user", [], MagicMock(llm_provider="ollama"), queue)
    return content, "".join(drain_queue(queue))


@given(answer_text, st.lists(st.integers(min_value=0), max_size=8))
def test_delimited_answer_streams_identically_for_any_split(answer, cuts):
    assume(not answer.lstrip().startswith(("{", "[")))
    tail = json.dumps({"citation_ids": ["a"], "confidence": 0.8})
    full = f"{answer}\n{CITATIONS_JSON_DELIMITER}\n{tail}"

    content, streamed = _stream(_split(full, cuts))

    assert content == full
    assert streamed == f"{answer}\n"


@given(answer_text, st.lists(st.integers(min_value=0), max_size=8))
def test_json_wrapper_never_leaks_for_any_split(answer, cuts):
    full = json.dumps({"answer": answer, "confidence": 0.7, "citation_ids": ["a"]})

    _content, streamed = _stream(_split(full, cuts))

    assert streamed == _extract_answer_from_json_response(full)
    assert "{" not in streamed and '"answer"' not in streamed
