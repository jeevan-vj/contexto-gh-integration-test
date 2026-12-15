"""Time helpers. PostgreSQL columns store naive UTC, so in-process "now" must match that shape."""

from datetime import UTC, datetime


def utc_now_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def utc_isoformat(value: datetime) -> str:
    """ISO 8601 with an explicit UTC offset. Browsers parse offset-less strings as local time."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC).isoformat()
    return value.astimezone(UTC).isoformat()
