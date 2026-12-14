"""Shared per-credential API budget for connectors (CF-5).

Every worker that calls a provider with the same credential draws from one per-second budget,
and a `Retry-After` from the provider pauses all of them. Redis backs the budget when Celery is
on; with Celery off there is one process, so an in-memory backend is enough.
"""

from __future__ import annotations

import asyncio
import math
import threading
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import lru_cache
from typing import Protocol

from redis import Redis

from app.config import get_settings

KEY_PREFIX = "contexto"
MAX_PAUSE_SECONDS = 300.0
DEFAULT_RETRY_AFTER_SECONDS = 1.0

# Returns milliseconds to wait (0 = granted). KEYS[1] pause key, KEYS[2] budget key prefix,
# ARGV[1] per-second budget (<= 0 means unlimited). Uses the server clock so workers agree on
# the current second.
_ACQUIRE_SCRIPT = """
local pause = redis.call('PTTL', KEYS[1])
if pause > 0 then return pause end
local limit = tonumber(ARGV[1])
if limit <= 0 then return 0 end
local t = redis.call('TIME')
local now_ms = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local sec = math.floor(now_ms / 1000)
local key = KEYS[2] .. ':' .. sec
local count = redis.call('INCR', key)
if count == 1 then redis.call('PEXPIRE', key, 2000) end
if count <= limit then return 0 end
return (sec + 1) * 1000 - now_ms
"""

# Extends the pause to ARGV[1] milliseconds; never shortens a longer pause already set.
_PAUSE_SCRIPT = """
local ms = tonumber(ARGV[1])
if redis.call('PTTL', KEYS[1]) < ms then redis.call('SET', KEYS[1], '1', 'PX', ms) end
return 0
"""


def parse_retry_after(value: str | None, *, now: datetime | None = None) -> float:
    """Seconds from a `Retry-After` header (delta-seconds or HTTP date), capped at MAX_PAUSE_SECONDS."""
    if not value:
        return DEFAULT_RETRY_AFTER_SECONDS
    value = value.strip()
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return DEFAULT_RETRY_AFTER_SECONDS
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        seconds = (when - (now or datetime.now(UTC))).total_seconds()
    if not math.isfinite(seconds) or seconds < 0:
        return DEFAULT_RETRY_AFTER_SECONDS
    return min(seconds, MAX_PAUSE_SECONDS)


def _pause_key(key: str) -> str:
    return f"{KEY_PREFIX}:api_pause:{key}"


def _budget_key(key: str) -> str:
    return f"{KEY_PREFIX}:api_budget:{key}"


class BudgetBackend(Protocol):
    def try_acquire(self, key: str, per_second: int) -> float:
        """Take one call from the budget; return 0, or the seconds to wait before trying again."""
        ...

    def pause(self, key: str, seconds: float) -> None: ...


class InMemoryBudgetBackend:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._pause_until: dict[str, float] = {}
        self._windows: dict[str, tuple[int, int]] = {}
        self._guard = threading.Lock()

    def try_acquire(self, key: str, per_second: int) -> float:
        with self._guard:
            now = self._clock()
            pause_until = self._pause_until.get(key, 0.0)
            if pause_until > now:
                return pause_until - now
            if per_second <= 0:
                return 0.0
            second = math.floor(now)
            window_second, count = self._windows.get(key, (second, 0))
            if window_second != second:
                count = 0
            if count < per_second:
                self._windows[key] = (second, count + 1)
                return 0.0
            return (second + 1) - now

    def pause(self, key: str, seconds: float) -> None:
        with self._guard:
            until = self._clock() + seconds
            if until > self._pause_until.get(key, 0.0):
                self._pause_until[key] = until


class RedisBudgetBackend:
    def __init__(self, client: Redis) -> None:
        self.client = client

    def try_acquire(self, key: str, per_second: int) -> float:
        wait_ms = self.client.eval(_ACQUIRE_SCRIPT, 2, _pause_key(key), _budget_key(key), per_second)
        return max(int(wait_ms), 0) / 1000

    def pause(self, key: str, seconds: float) -> None:
        self.client.eval(_PAUSE_SCRIPT, 1, _pause_key(key), max(int(seconds * 1000), 1))


class SourceApiLimiter:
    def __init__(
        self,
        backend: BudgetBackend,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.backend = backend
        self._sleep = sleep

    async def acquire(self, key: str, *, per_second: int) -> None:
        """Wait until the key's budget allows one call and no Retry-After pause is active."""
        while True:
            wait = await asyncio.to_thread(self.backend.try_acquire, key, per_second)
            if wait <= 0:
                return
            await self._sleep(wait)

    async def report_retry_after(self, key: str, seconds: float) -> None:
        """Pause every caller sharing the key for `seconds` (capped at MAX_PAUSE_SECONDS)."""
        await asyncio.to_thread(self.backend.pause, key, min(max(seconds, 0.0), MAX_PAUSE_SECONDS))


@lru_cache(maxsize=1)
def get_api_limiter() -> SourceApiLimiter:
    settings = get_settings()
    if settings.use_celery:
        client = Redis.from_url(settings.redis_url, socket_timeout=5, socket_connect_timeout=5)
        return SourceApiLimiter(RedisBudgetBackend(client))
    return SourceApiLimiter(InMemoryBudgetBackend())
