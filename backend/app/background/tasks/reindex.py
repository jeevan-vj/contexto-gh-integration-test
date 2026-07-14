"""Celery task for tenant re-index (E3)."""

from celery import shared_task

from app.ingestion.reindex import run_reindex_sync


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
    acks_late=True,
)
def process_reindex_job(self, reindex_job_id: int) -> dict:
    return run_reindex_sync(reindex_job_id)
