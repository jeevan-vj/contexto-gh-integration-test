"""Timezone-aware schedule helpers for personal briefings."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def validate_timezone(timezone_name: str) -> str:
    try:
        ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Invalid IANA timezone: {timezone_name}") from exc
    return timezone_name


def parse_schedule_time(schedule_time: str) -> tuple[int, int]:
    hour_s, minute_s = schedule_time.split(":", 1)
    hour, minute = int(hour_s), int(minute_s)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Invalid schedule_time: {schedule_time}")
    return hour, minute


def compute_next_run_at(
    *,
    schedule_time: str,
    timezone_name: str,
    after: datetime | None = None,
) -> datetime:
    """Return next local schedule occurrence as naive UTC datetime (DB convention)."""
    validate_timezone(timezone_name)
    hour, minute = parse_schedule_time(schedule_time)
    tz = ZoneInfo(timezone_name)

    if after is None:
        after = datetime.now(UTC)
    elif after.tzinfo is None:
        after = after.replace(tzinfo=UTC)
    else:
        after = after.astimezone(UTC)

    local_after = after.astimezone(tz)
    candidate = local_after.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= local_after:
        candidate = candidate + timedelta(days=1)
    return candidate.astimezone(UTC).replace(tzinfo=None)


def default_evidence_window(
    *,
    briefing_type: str,
    window_end: datetime,
    last_cursor: datetime | None = None,
) -> tuple[datetime, datetime]:
    """Compute inclusive evidence window [start, end) in naive UTC."""
    end = window_end.replace(tzinfo=None) if window_end.tzinfo else window_end
    if last_cursor is not None:
        start = last_cursor.replace(tzinfo=None) if last_cursor.tzinfo else last_cursor
        if start < end:
            return start, end
    hours = 16 if briefing_type == "morning_focus" else 12
    return end - timedelta(hours=hours), end
