"""TDD: per-tenant rate limiting (P3)."""

import time

import pytest

from app.errors import ContextoError
from app.security.rate_limit import InMemoryRateLimiter, check_tenant_rate_limit


class TestInMemoryRateLimiter:
    def test_allows_under_limit(self):
        limiter = InMemoryRateLimiter()
        assert limiter.allow("tenant:1", limit=3, window_seconds=60) is True
        assert limiter.allow("tenant:1", limit=3, window_seconds=60) is True

    def test_blocks_over_limit(self):
        limiter = InMemoryRateLimiter()
        for _ in range(3):
            limiter.allow("tenant:1", limit=3, window_seconds=60)
        assert limiter.allow("tenant:1", limit=3, window_seconds=60) is False

    def test_window_resets(self):
        limiter = InMemoryRateLimiter()
        limiter.allow("k", limit=1, window_seconds=1)
        assert limiter.allow("k", limit=1, window_seconds=1) is False
        time.sleep(1.1)
        assert limiter.allow("k", limit=1, window_seconds=1) is True


class TestCheckTenantRateLimit:
    def test_raises_when_exceeded(self):
        tenant_id = 888_888
        with pytest.raises(ContextoError) as exc:
            for _ in range(4):
                check_tenant_rate_limit(
                    tenant_id=tenant_id,
                    limit=3,
                    window_seconds=60,
                    enabled=True,
                )
        assert exc.value.code == "RATE_LIMITED"
