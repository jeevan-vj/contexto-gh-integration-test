"""Cross-process coordination for connector scheduling (CF-3): the Beat lock and per-instance fences.

Redis backs both when Celery is on. With Celery off there is one process, so an in-memory
backend is enough. Fences and locks carry a TTL so a crashed worker never blocks an instance
for longer than that.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from functools import lru_cache
from typing import Literal, Protocol

from redis import Redis

from app.config import get_settings

KEY_PREFIX = "contexto"

# Delete the lock only if it still holds our token, so an expired lock taken over by another
# Beat process is not released by the first one.
_RELEASE_SCRIPT = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"


FenceKind = Literal["sync", "prune"]


class Coordinator(Protocol):
    def acquire_lock(self, name: str, *, ttl_seconds: int) -> bool: ...
    def release_lock(self, name: str) -> None: ...
    def set_fence(self, instance_id: int, *, ttl_seconds: int, kind: FenceKind = "sync") -> bool: ...
    def clear_fence(self, instance_id: int, *, kind: FenceKind = "sync") -> None: ...


def _lock_key(name: str) -> str:
    return f"{KEY_PREFIX}:lock:{name}"


def _fence_key(instance_id: int, kind: FenceKind) -> str:
    return f"{KEY_PREFIX}:connector_fence:{kind}:{instance_id}"


class RedisCoordinator:
    def __init__(self, client: Redis) -> None:
        self.client = client
        self._tokens: dict[str, str] = {}

    def acquire_lock(self, name: str, *, ttl_seconds: int) -> bool:
        token = uuid.uuid4().hex
        if not self.client.set(_lock_key(name), token, nx=True, ex=ttl_seconds):
            return False
        self._tokens[name] = token
        return True

    def release_lock(self, name: str) -> None:
        token = self._tokens.pop(name, None)
        if token is not None:
            self.client.eval(_RELEASE_SCRIPT, 1, _lock_key(name), token)

    def set_fence(self, instance_id: int, *, ttl_seconds: int, kind: FenceKind = "sync") -> bool:
        return bool(self.client.set(_fence_key(instance_id, kind), "1", nx=True, ex=ttl_seconds))

    def clear_fence(self, instance_id: int, *, kind: FenceKind = "sync") -> None:
        self.client.delete(_fence_key(instance_id, kind))


class InMemoryCoordinator:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._expiry: dict[str, float] = {}
        self._guard = threading.Lock()

    def _set_nx(self, key: str, ttl_seconds: int) -> bool:
        with self._guard:
            now = self._clock()
            if self._expiry.get(key, 0.0) > now:
                return False
            self._expiry[key] = now + ttl_seconds
            return True

    def _delete(self, key: str) -> None:
        with self._guard:
            self._expiry.pop(key, None)

    def acquire_lock(self, name: str, *, ttl_seconds: int) -> bool:
        return self._set_nx(_lock_key(name), ttl_seconds)

    def release_lock(self, name: str) -> None:
        self._delete(_lock_key(name))

    def set_fence(self, instance_id: int, *, ttl_seconds: int, kind: FenceKind = "sync") -> bool:
        return self._set_nx(_fence_key(instance_id, kind), ttl_seconds)

    def clear_fence(self, instance_id: int, *, kind: FenceKind = "sync") -> None:
        self._delete(_fence_key(instance_id, kind))


@lru_cache(maxsize=1)
def get_coordinator() -> Coordinator:
    settings = get_settings()
    if settings.use_celery:
        return RedisCoordinator(Redis.from_url(settings.redis_url, socket_timeout=5, socket_connect_timeout=5))
    return InMemoryCoordinator()
