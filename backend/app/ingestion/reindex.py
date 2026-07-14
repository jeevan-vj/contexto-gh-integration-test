"""Re-embed ingested document sources for a tenant (E3)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.documents import ingest_document_file
from app.logging import get_logger
from app.models.db import IngestionJob, ReindexJob, SessionLocal
from app.storage import get_storage_provider


logger = get_logger(__name__)


@dataclass(frozen=True)
class ReindexSource:
    source_name: str
    source_type: str
    project_id: int
    source_url: str | None


def list_reindex_document_sources(
    db: Session,
    tenant_id: int,
    project_id: int | None,
) -> list[ReindexSource]:
    """Distinct completed document sources with a stored URL."""
    stmt = (
        select(IngestionJob)
        .where(
            IngestionJob.tenant_id == tenant_id,
            IngestionJob.status == "completed",
            IngestionJob.source_type == "document",
            IngestionJob.source_url.isnot(None),
        )
        .order_by(IngestionJob.created_at.desc())
    )
    if project_id is not None:
        stmt = stmt.where(IngestionJob.project_id == project_id)

    seen: set[tuple[str, int]] = set()
    sources: list[ReindexSource] = []
    for job in db.scalars(stmt).all():
        key = (job.source_name, job.project_id)
        if key in seen:
            continue
        seen.add(key)
        sources.append(
            ReindexSource(
                source_name=job.source_name,
                source_type=job.source_type,
                project_id=job.project_id,
                source_url=job.source_url,
            )
        )
    return sources


def run_reindex_sync(reindex_job_id: int) -> dict:
    """Re-ingest all document sources for a reindex job."""
    db = SessionLocal()
    try:
        job = db.get(ReindexJob, reindex_job_id)
        if job is None:
            return {"status": "failed", "error": "job not found"}

        sources = list_reindex_document_sources(db, job.tenant_id, job.project_id)
        job.status = "running"
        job.sources_total = len(sources)
        job.sources_done = 0
        db.commit()

        storage = get_storage_provider()
        failed = 0
        for src in sources:
            try:
                if not src.source_url:
                    continue
                path = _resolve_storage_path(storage, job.tenant_id, src.project_id, src.source_name)
                if path is None or not path.exists():
                    logger.warning("reindex_skip_missing_file", source_name=src.source_name)
                    continue
                ingest_document_file(
                    file_path=path,
                    tenant_id=job.tenant_id,
                    project_id=src.project_id,
                    source_url=src.source_url,
                    source_name=src.source_name,
                )
            except Exception as exc:
                failed += 1
                logger.error("reindex_source_failed", source_name=src.source_name, error=str(exc))
            job.sources_done += 1
            db.commit()

        job.status = "failed" if failed and failed == len(sources) else "completed"
        db.commit()
        return {
            "status": job.status,
            "sources_total": job.sources_total,
            "sources_done": job.sources_done,
            "failed": failed,
        }
    finally:
        db.close()


def _resolve_storage_path(storage, tenant_id: int, project_id: int, filename: str) -> Path | None:
    path = storage.get_path(tenant_id, project_id, filename)
    return path
