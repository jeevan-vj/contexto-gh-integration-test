"""Test doubles for chat streaming tests."""

from __future__ import annotations

import json
import queue
import threading
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path


@dataclass
class FakeChunk:
    content: str


class FakeStreamingLLM:
    """Stands in for a LangChain chat model's .stream()."""

    def __init__(
        self,
        chunks: list[str],
        *,
        delay_s: float = 0.0,
        raise_after: int | None = None,
        exc: Exception | None = None,
        endless: bool = False,
    ) -> None:
        self.chunks = chunks
        self.delay_s = delay_s
        self.raise_after = raise_after
        self.exc = exc or RuntimeError("provider exploded")
        self.endless = endless
        self.yielded = 0
        self.closed = threading.Event()

    @classmethod
    def from_fixture(cls, path: Path, *, speed: float = 1.0) -> FakeStreamingLLM:
        """Replay an NDJSON transcript from `tests/fixtures/llm_streams`. `speed=0` drops recorded delays."""
        lines = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        chunks = [line for line in lines if line["t"] == "chunk"]
        gaps = [(b["ms"] - a["ms"]) / 1000 for a, b in zip(chunks, chunks[1:])]
        average_gap = sum(gaps) / len(gaps) if gaps else 0.0
        return cls([line["text"] for line in chunks], delay_s=average_gap * speed)

    def stream(self, _messages) -> Iterator[FakeChunk]:
        try:
            index = 0
            while True:
                if self.raise_after is not None and self.yielded >= self.raise_after:
                    raise self.exc
                if index >= len(self.chunks):
                    if not self.endless:
                        return
                    index = 0
                if self.delay_s:
                    time.sleep(self.delay_s)
                self.yielded += 1
                yield FakeChunk(self.chunks[index])
                index += 1
        finally:
            self.closed.set()


class FakeRequest:
    """Minimal Request double for _stream_chat_response."""

    def __init__(self, disconnect_after_polls: int | None = None) -> None:
        self.polls = 0
        self.disconnect_after_polls = disconnect_after_polls

    async def is_disconnected(self) -> bool:
        self.polls += 1
        return self.disconnect_after_polls is not None and self.polls > self.disconnect_after_polls

    async def stop_reason(self) -> str | None:
        return "client_disconnected" if await self.is_disconnected() else None


def drain_queue(token_queue: queue.Queue) -> list:
    """Return every item currently in the queue without blocking."""
    items: list = []
    while True:
        try:
            items.append(token_queue.get_nowait())
        except queue.Empty:
            return items


def parse_sse(raw: bytes | str) -> list[dict]:
    """Return [{"id", "type", "payload", "comment"}, ...] for each SSE frame."""
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    frames: list[dict] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        frame: dict = {"id": None, "type": None, "payload": None, "comment": None}
        for line in block.split("\n"):
            if line.startswith(":"):
                frame["comment"] = line[1:].strip()
            elif line.startswith("id:"):
                frame["id"] = line[3:].strip()
            elif line.startswith("data:"):
                event = json.loads(line[5:].strip())
                frame["type"] = event["type"]
                frame["payload"] = event["payload"]
        frames.append(frame)
    return frames


async def collect(gen: AsyncIterator[bytes]) -> list[dict]:
    chunks = [chunk async for chunk in gen]
    return parse_sse(b"".join(chunks))
