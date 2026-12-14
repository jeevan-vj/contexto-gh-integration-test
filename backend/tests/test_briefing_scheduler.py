"""Tests for briefing schedule helpers and Celery dispatch."""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

from app.background.tasks.briefing import dispatch_due_briefings_core
from app.briefings.schedule import compute_next_run_at, default_evidence_window, validate_timezone
from app.models.db import BriefingDefinition


def test_validate_timezone_rejects_unknown():
    try:
        validate_timezone("Mars/Olympus")
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_compute_next_run_at_advances_past_current():
    after = datetime(2026, 8, 13, 20, 0, tzinfo=UTC)  # 08:00 NZST next day-ish
    nxt = compute_next_run_at(
        schedule_time="08:00",
        timezone_name="Pacific/Auckland",
        after=after,
    )
    assert nxt.tzinfo is None
    assert nxt > after.replace(tzinfo=None)


def test_compute_next_run_at_same_day_when_before_slot():
    # 2026-08-13 10:00 UTC = 22:00 NZST previous calendar day evening... use UTC tz
    after = datetime(2026, 8, 13, 7, 0, tzinfo=UTC)
    nxt = compute_next_run_at(schedule_time="08:00", timezone_name="UTC", after=after)
    assert nxt == datetime(2026, 8, 13, 8, 0)


def test_default_evidence_window_uses_cursor():
    end = datetime(2026, 8, 14, 8, 0)
    start, got_end = default_evidence_window(
        briefing_type="morning_focus",
        window_end=end,
        last_cursor=datetime(2026, 8, 13, 18, 0),
    )
    assert start == datetime(2026, 8, 13, 18, 0)
    assert got_end == end


def test_dispatch_due_briefings_claims_and_enqueues():
    briefing = MagicMock(spec=BriefingDefinition)
    briefing.id = 7
    briefing.enabled = True
    briefing.schedule_time = "08:00"
    briefing.timezone = "UTC"
    briefing.next_run_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=1)

    db = MagicMock()
    db.scalars.return_value.all.return_value = [briefing]

    with patch("app.background.tasks.briefing.SessionLocal", return_value=db):
        with patch("app.background.tasks.briefing.run_briefing") as mock_task:
            mock_task.delay = MagicMock()
            claimed = dispatch_due_briefings_core(now=datetime.now(UTC).replace(tzinfo=None))

    assert claimed == 1
    assert briefing.next_run_at is not None
    mock_task.delay.assert_called_once_with(7)
    db.commit.assert_called()
