"""Synchronous text ingestion job orchestration (MCP / shared callers)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.text import ingest_text_content
from app.logging import get_logger
from app.models.db import IngestionJob, Project

logger = get_logger(__name__)

SOURCE_NAME_MAX_LEN = 255
SOURCE_URL_MAX_LEN = 512


class TextIngestValidationError(ValueError):
    """Raised when text ingest inputs fail validation."""


def validate_project_belongs_to_tenant(db: Session, *, tenant_id: int, project_id: int) -> Project:
    project = db.scalar(
        select(Project).where(Project.id == project_id, Project.tenant_id == tenant_id)
    )
    if project is None:
        raise TextIngestValidationError(
            f"Project {project_id} was not found for tenant {tenant_id}."
        )
    return project


def run_text_ingest_job(
    db: Session,
    *,
    tenant_id: int,
    project_id: int,
    source_name: str,
    content: str,
    source_url: str = "",
    source_type: str = "document",
) -> tuple[IngestionJob, int]:
    """Create an IngestionJob, upsert text chunks, and persist completed/failed status."""
    name = (source_name or "").strip()
    if not name:
        raise TextIngestValidationError("source_name must not be empty.")
    if len(name) > SOURCE_NAME_MAX_LEN:
        raise TextIngestValidationError(
            f"source_name exceeds maximum length of {SOURCE_NAME_MAX_LEN} characters."
        )

    url = (source_url or "").strip()
    if len(url) > SOURCE_URL_MAX_LEN:
        raise TextIngestValidationError(
            f"source_url exceeds maximum length of {SOURCE_URL_MAX_LEN} characters."
        )

    validate_project_belongs_to_tenant(db, tenant_id=tenant_id, project_id=project_id)

    job = IngestionJob(
        tenant_id=tenant_id,
        project_id=project_id,
        source_type=source_type,
        source_name=name,
        source_url=url or None,
        storage_provider=None,
        status="running",
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    try:
        chunk_count = ingest_text_content(
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=name,
            text=content,
            source_type=source_type,
            source_url=url,
        )
        job.status = "completed"
        db.commit()
        db.refresh(job)
        logger.info(
            "mcp_text_ingest_completed",
            job_id=job.id,
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=name,
            chunk_count=chunk_count,
        )
        return job, chunk_count
    except Exception:
        job.status = "failed"
        db.commit()
        logger.exception(
            "mcp_text_ingest_failed",
            job_id=job.id,
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=name,
        )
        raise
