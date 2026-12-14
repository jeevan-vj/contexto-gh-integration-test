"""Time helpers. PostgreSQL columns store naive UTC, so in-process "now" must match that shape."""

from datetime import UTC, datetime


def utc_now_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)
