"""Celery tasks for async document ingestion (E5)."""

from celery import shared_task

from app.ingestion.document_job import run_document_ingest_job


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
    acks_late=True,
)
def process_document_ingest(self, job_id: int) -> dict:
    return run_document_ingest_job(job_id)
