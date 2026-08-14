"""Per-tenant rate limiting (P3)."""

from __future__ import annotations

import time
from collections import defaultdict
from threading import Lock

from app.errors import ContextoError


class InMemoryRateLimiter:
    """Fixed-window counter (single-process; use Redis for multi-worker production)."""

    def __init__(self) -> None:
        self._events: dict[str, list[float]] = defaultdict(list)
        self._lock = Lock()

    def allow(self, key: str, *, limit: int, window_seconds: int) -> bool:
        now = time.time()
        cutoff = now - window_seconds
        with self._lock:
            bucket = [t for t in self._events[key] if t > cutoff]
            if len(bucket) >= limit:
                self._events[key] = bucket
                return False
            bucket.append(now)
            self._events[key] = bucket
            return True


_limiter = InMemoryRateLimiter()


def check_tenant_rate_limit(
    *,
    tenant_id: int,
    limit: int,
    window_seconds: int,
    enabled: bool = True,
) -> None:
    if not enabled:
        return
    key = f"tenant:{tenant_id}"
    if not _limiter.allow(key, limit=limit, window_seconds=window_seconds):
        raise ContextoError(
            "RATE_LIMITED",
            "Too many requests for this tenant. Please try again shortly.",
            status_code=429,
        )


def check_user_rate_limit(
    *,
    user_id: int,
    limit: int,
    window_seconds: int,
    enabled: bool = True,
    key_prefix: str = "user",
) -> None:
    """User-scoped rate limit (used for all_authorized / generic chat)."""
    if not enabled:
        return
    key = f"{key_prefix}:{user_id}"
    if not _limiter.allow(key, limit=limit, window_seconds=window_seconds):
        raise ContextoError(
            "RATE_LIMITED",
            "Too many requests. Please try again shortly.",
            status_code=429,
        )
