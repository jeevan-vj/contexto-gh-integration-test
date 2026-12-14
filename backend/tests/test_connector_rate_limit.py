"""CF-5: shared per-credential API budget and Retry-After pauses."""

import os
import uuid
from datetime import UTC, datetime

import pytest
from redis import Redis
from redis.exceptions import RedisError

from app.connectors.rate_limit import (
    MAX_PAUSE_SECONDS,
    InMemoryBudgetBackend,
    RedisBudgetBackend,
    SourceApiLimiter,
    parse_retry_after,
)


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _limiter(clock: FakeClock) -> SourceApiLimiter:
    return SourceApiLimiter(InMemoryBudgetBackend(clock=clock), sleep=clock.sleep)


class TestParseRetryAfter:
    def test_seconds(self):
        assert parse_retry_after("7") == 7.0

    def test_missing_or_invalid_uses_default(self):
        assert parse_retry_after(None) == 1.0
        assert parse_retry_after("soon") == 1.0
        assert parse_retry_after("-3") == 1.0

    def test_http_date(self):
        now = datetime(2026, 12, 15, 10, 0, 0, tzinfo=UTC)
        assert parse_retry_after("Tue, 15 Dec 2026 10:00:30 GMT", now=now) == 30.0

    def test_capped(self):
        assert parse_retry_after("99999") == MAX_PAUSE_SECONDS


class TestInMemoryLimiter:
    async def test_calls_within_budget_do_not_wait(self):
        clock = FakeClock()
        limiter = _limiter(clock)
        for _ in range(3):
            await limiter.acquire("graph:t:c", per_second=3)
        assert clock.sleeps == []

    async def test_call_over_budget_waits_for_next_second(self):
        clock = FakeClock(start=1000.25)
        limiter = _limiter(clock)
        for _ in range(2):
            await limiter.acquire("graph:t:c", per_second=2)
        await limiter.acquire("graph:t:c", per_second=2)
        assert clock.sleeps == [pytest.approx(0.75)]

    async def test_budgets_are_per_key(self):
        clock = FakeClock()
        limiter = _limiter(clock)
        await limiter.acquire("jira:https://a.atlassian.net", per_second=1)
        await limiter.acquire("jira:https://b.atlassian.net", per_second=1)
        assert clock.sleeps == []

    async def test_zero_budget_means_unlimited(self):
        clock = FakeClock()
        limiter = _limiter(clock)
        for _ in range(50):
            await limiter.acquire("graph:t:c", per_second=0)
        assert clock.sleeps == []

    async def test_retry_after_pauses_every_caller_on_the_key(self):
        clock = FakeClock()
        backend = InMemoryBudgetBackend(clock=clock)
        first = SourceApiLimiter(backend, sleep=clock.sleep)
        second = SourceApiLimiter(backend, sleep=clock.sleep)
        await first.report_retry_after("graph:t:c", 5)
        await second.acquire("graph:t:c", per_second=0)
        assert clock.sleeps == [pytest.approx(5.0)]
        await second.acquire("graph:other:c", per_second=0)
        assert clock.sleeps == [pytest.approx(5.0)]

    async def test_shorter_retry_after_does_not_shrink_pause(self):
        clock = FakeClock()
        limiter = _limiter(clock)
        await limiter.report_retry_after("k", 10)
        await limiter.report_retry_after("k", 2)
        await limiter.acquire("k", per_second=0)
        assert clock.sleeps == [pytest.approx(10.0)]


def _test_redis() -> Redis | None:
    url = os.environ.get("CONTEXTO_TEST_REDIS_URL", "redis://127.0.0.1:6380/15")
    client = Redis.from_url(url, socket_timeout=1, socket_connect_timeout=1)
    try:
        client.ping()
    except RedisError:
        return None
    return client


@pytest.mark.integration
class TestRedisBackend:
    @pytest.fixture
    def redis_client(self):
        client = _test_redis()
        if client is None:
            pytest.skip("Redis not reachable (set CONTEXTO_TEST_REDIS_URL)")
        yield client
        client.close()

    def test_budget_and_pause(self, redis_client):
        backend = RedisBudgetBackend(redis_client)
        key = f"test:{uuid.uuid4().hex}"
        assert backend.try_acquire(key, 2) == 0
        assert backend.try_acquire(key, 2) == 0
        wait = backend.try_acquire(key, 2)
        assert 0 < wait <= 1.0
        other = f"test:{uuid.uuid4().hex}"
        backend.pause(other, 3)
        assert 2.0 < backend.try_acquire(other, 0) <= 3.0
        backend.pause(other, 1)
        assert backend.try_acquire(other, 0) > 2.0
