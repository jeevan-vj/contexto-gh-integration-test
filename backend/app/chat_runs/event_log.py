"""Sequenced event log per chat run.

Every frame of a run gets a sequence number starting at 1. Responses tail the log, so a reload or
second tab can replay from a cursor. Redis is used when Celery (and so Redis) is enabled; otherwise an
in-process log serves a single API worker.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

import redis.asyncio as redis_asyncio

from app.config import get_settings

RunEvent = tuple[int, str, dict]
TERMINAL_EVENTS = frozenset({"done", "error", "run_interrupted"})
MAX_STREAM_LENGTH = 10_000
POLL_SECONDS = 0.05


class RunEventLog(Protocol):
    async def append(self, run_id: str, event_type: str, payload: dict) -> int: ...

    async def read_after(self, run_id: str, after: int, block_ms: int = 0) -> list[RunEvent]: ...

    async def mark_terminal(self, run_id: str) -> None: ...

    async def is_terminal(self, run_id: str) -> bool: ...

    async def last_activity(self, run_id: str) -> float | None: ...

    async def request_cancel(self, run_id: str) -> None: ...

    async def cancel_requested(self, run_id: str) -> bool: ...

    async def touch_subscriber(self, run_id: str) -> None: ...

    async def last_subscriber_seen(self, run_id: str) -> float | None: ...


@dataclass
class _MemoryRun:
    events: list[RunEvent] = field(default_factory=list)
    terminal_at: float | None = None
    last_activity: float | None = None
    cancel_requested: bool = False
    subscriber_seen: float | None = None


class InMemoryRunEventLog:
    """Single-process log. Polls instead of using asyncio primitives so it works across event loops."""

    def __init__(self, terminal_ttl_seconds: int = 3600) -> None:
        self._runs: dict[str, _MemoryRun] = {}
        self._lock = threading.Lock()
        self._ttl = terminal_ttl_seconds

    def _run(self, run_id: str) -> _MemoryRun:
        run = self._runs.get(run_id)
        if run is None:
            self._purge_expired()
            run = self._runs[run_id] = _MemoryRun()
        return run

    def _purge_expired(self) -> None:
        cutoff = time.time() - self._ttl
        for run_id in [k for k, v in self._runs.items() if v.terminal_at is not None and v.terminal_at < cutoff]:
            del self._runs[run_id]

    async def append(self, run_id: str, event_type: str, payload: dict) -> int:
        with self._lock:
            run = self._run(run_id)
            seq = len(run.events) + 1
            run.events.append((seq, event_type, payload))
            run.last_activity = time.time()
            return seq

    async def read_after(self, run_id: str, after: int, block_ms: int = 0) -> list[RunEvent]:
        deadline = time.monotonic() + block_ms / 1000
        while True:
            with self._lock:
                run = self._runs.get(run_id)
                events = [event for event in run.events if event[0] > after] if run else []
                done = run is not None and run.terminal_at is not None
            if events or done or time.monotonic() >= deadline:
                return events
            await asyncio.sleep(POLL_SECONDS)

    async def mark_terminal(self, run_id: str) -> None:
        with self._lock:
            self._run(run_id).terminal_at = time.time()

    async def is_terminal(self, run_id: str) -> bool:
        with self._lock:
            run = self._runs.get(run_id)
            return run is not None and run.terminal_at is not None

    async def last_activity(self, run_id: str) -> float | None:
        with self._lock:
            run = self._runs.get(run_id)
            return run.last_activity if run else None

    async def request_cancel(self, run_id: str) -> None:
        with self._lock:
            self._run(run_id).cancel_requested = True

    async def cancel_requested(self, run_id: str) -> bool:
        with self._lock:
            run = self._runs.get(run_id)
            return run is not None and run.cancel_requested

    async def touch_subscriber(self, run_id: str) -> None:
        with self._lock:
            self._run(run_id).subscriber_seen = time.time()

    async def last_subscriber_seen(self, run_id: str) -> float | None:
        with self._lock:
            run = self._runs.get(run_id)
            return run.subscriber_seen if run else None


class RedisRunEventLog:
    """Redis Streams log. Stream ids are `0-<seq>`, so the SSE `id:` maps to the stream id directly."""

    SUBSCRIBER_TTL_SECONDS = 60
    CANCEL_TTL_SECONDS = 3600

    def __init__(self, url: str, terminal_ttl_seconds: int = 3600) -> None:
        self._redis = redis_asyncio.from_url(url, decode_responses=True)
        self._ttl = terminal_ttl_seconds

    @staticmethod
    def _key(run_id: str, suffix: str = "") -> str:
        return f"chat:run:{run_id}{suffix}"

    async def append(self, run_id: str, event_type: str, payload: dict) -> int:
        seq = int(await self._redis.incr(self._key(run_id, ":seq")))
        await self._redis.xadd(
            self._key(run_id),
            {"type": event_type, "payload": json.dumps(payload), "at": str(time.time())},
            id=f"0-{seq}",
            maxlen=MAX_STREAM_LENGTH,
            approximate=True,
        )
        return seq

    @staticmethod
    def _decode(entries) -> list[RunEvent]:
        return [
            (int(entry_id.split("-", 1)[1]), fields["type"], json.loads(fields["payload"]))
            for entry_id, fields in entries
        ]

    async def read_after(self, run_id: str, after: int, block_ms: int = 0) -> list[RunEvent]:
        key = self._key(run_id)
        events = self._decode(await self._redis.xrange(key, min=f"(0-{after}", max="+"))
        if events or block_ms <= 0 or await self.is_terminal(run_id):
            return events
        response = await self._redis.xread({key: f"0-{after}"}, block=block_ms)
        return self._decode(response[0][1]) if response else []

    async def mark_terminal(self, run_id: str) -> None:
        await self._redis.set(self._key(run_id, ":terminal"), "1", ex=self._ttl)
        for suffix in ("", ":seq", ":cancel"):
            await self._redis.expire(self._key(run_id, suffix), self._ttl)

    async def is_terminal(self, run_id: str) -> bool:
        return bool(await self._redis.exists(self._key(run_id, ":terminal")))

    async def last_activity(self, run_id: str) -> float | None:
        last = await self._redis.xrevrange(self._key(run_id), count=1)
        return float(last[0][1].get("at", 0)) if last else None

    async def request_cancel(self, run_id: str) -> None:
        await self._redis.set(self._key(run_id, ":cancel"), "1", ex=self.CANCEL_TTL_SECONDS)

    async def cancel_requested(self, run_id: str) -> bool:
        return bool(await self._redis.exists(self._key(run_id, ":cancel")))

    async def touch_subscriber(self, run_id: str) -> None:
        await self._redis.set(self._key(run_id, ":seen"), str(time.time()), ex=self.SUBSCRIBER_TTL_SECONDS)

    async def last_subscriber_seen(self, run_id: str) -> float | None:
        seen = await self._redis.get(self._key(run_id, ":seen"))
        return float(seen) if seen else None

    async def ttl_seconds(self, run_id: str) -> int:
        return int(await self._redis.ttl(self._key(run_id)))


@lru_cache
def get_run_event_log() -> RunEventLog:
    """`auto` follows USE_CELERY: Redis when Celery (and so Redis) is on, otherwise in-process."""
    settings = get_settings()
    backend = settings.chat_run_log_backend
    if backend == "redis" or (backend == "auto" and settings.use_celery):
        return RedisRunEventLog(settings.redis_url, terminal_ttl_seconds=settings.chat_run_log_ttl_seconds)
    return InMemoryRunEventLog(terminal_ttl_seconds=settings.chat_run_log_ttl_seconds)
