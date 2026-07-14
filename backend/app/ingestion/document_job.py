"""Run document ingestion job from storage (E5)."""

from __future__ import annotations

from app.ingestion.documents import ingest_document_file
from app.logging import get_logger
from app.models.db import IngestionJob, SessionLocal
from app.storage import get_storage_provider


logger = get_logger(__name__)


def run_document_ingest_job(job_id: int) -> dict:
    db = SessionLocal()
    job = None
    try:
        job = db.get(IngestionJob, job_id)
        if job is None:
            return {"status": "failed", "error": "job not found"}

        job.status = "running"
        db.commit()

        storage = get_storage_provider()
        path = storage.get_path(job.tenant_id, job.project_id, job.source_name)
        if path is None or not path.exists():
            job.status = "failed"
            db.commit()
            return {"status": "failed", "error": "stored file missing"}

        chunk_count = ingest_document_file(
            file_path=path,
            tenant_id=job.tenant_id,
            project_id=job.project_id,
            source_url=job.source_url or "",
            source_name=job.source_name,
        )
        job.status = "completed"
        db.commit()
        logger.info("async_ingest_completed", job_id=job_id, chunk_count=chunk_count)
        return {"status": "completed", "chunk_count": chunk_count}
    except Exception as exc:
        if job is not None:
            job.status = "failed"
            db.commit()
        logger.exception("async_ingest_failed", job_id=job_id)
        return {"status": "failed", "error": str(exc)}
    finally:
        db.close()
