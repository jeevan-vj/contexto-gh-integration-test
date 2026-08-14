"""Celery tasks for scheduled personal briefings."""

from __future__ import annotations

from datetime import UTC, datetime

from celery import shared_task
from sqlalchemy import select

from app.briefings.runner import run_briefing_generation
from app.briefings.schedule import compute_next_run_at
from app.logging import get_logger
from app.models.db import BriefingDefinition, SessionLocal

logger = get_logger(__name__)


def dispatch_due_briefings_core(now: datetime | None = None) -> int:
    """Claim due briefing definitions and enqueue/run them. Returns claimed count."""
    db = SessionLocal()
    claimed = 0
    try:
        current = now or datetime.now(UTC).replace(tzinfo=None)
        due = list(
            db.scalars(
                select(BriefingDefinition).where(
                    BriefingDefinition.enabled.is_(True),
                    BriefingDefinition.next_run_at.is_not(None),
                    BriefingDefinition.next_run_at <= current,
                )
            ).all()
        )
        for briefing in due:
            # Atomically advance next_run_at before executing to avoid duplicate dispatch.
            briefing.next_run_at = compute_next_run_at(
                schedule_time=briefing.schedule_time,
                timezone_name=briefing.timezone,
                after=current,
            )
            db.commit()
            claimed += 1
            try:
                run_briefing.delay(briefing.id)
            except Exception:
                # Fall back to in-process generation if broker unavailable.
                logger.warning("briefing_enqueue_failed_fallback", briefing_id=briefing.id)
                run_briefing_core(briefing.id)
        return claimed
    finally:
        db.close()


def run_briefing_core(briefing_id: int) -> None:
    db = SessionLocal()
    try:
        briefing = db.scalar(select(BriefingDefinition).where(BriefingDefinition.id == briefing_id))
        if not briefing:
            return
        run_briefing_generation(db, briefing=briefing, force=False)
    finally:
        db.close()


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def dispatch_due_briefings(self) -> int:
    try:
        return dispatch_due_briefings_core()
    except Exception as exc:
        raise self.retry(exc=exc) from exc


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def run_briefing(self, briefing_id: int) -> None:
    try:
        run_briefing_core(briefing_id)
    except Exception as exc:
        raise self.retry(exc=exc) from exc
