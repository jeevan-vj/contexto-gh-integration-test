import tempfile
from pathlib import Path

import structlog
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.ingestion.documents import ingest_document_file
from app.ingestion.email import ingest_email_file
from app.ingestion.video import ingest_video_file
from app.logging import get_logger
from app.models.db import IngestionJob
from app.models.schemas import IngestionJobOut, IngestionStatusOut
from app.security.tenant import enforce_tenant_access
from app.storage import get_storage_provider


router = APIRouter(prefix="/api/ingest", tags=["ingestion"])
logger = get_logger(__name__)


def _write_temp_file(upload: UploadFile) -> Path:
    suffix = Path(upload.filename or "upload.bin").suffix
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(upload.file.read())
        return Path(tmp.name)


@router.post("/documents", response_model=IngestionStatusOut)
def ingest_documents(
    tenant_id: int = Form(...),
    project_id: int = Form(...),
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IngestionStatusOut:
    structlog.contextvars.bind_contextvars(user_id=current_user["id"], tenant_id=tenant_id, project_id=project_id)
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    path = _write_temp_file(file)
    filename = file.filename or path.name
    job = IngestionJob(tenant_id=tenant_id, project_id=project_id, source_type="document", source_name=filename, status="running")
    db.add(job)
    db.commit()
    db.refresh(job)
    logger.info("ingestion_started", job_id=job.id, source_type="document", source_name=job.source_name)

    try:
        storage = get_storage_provider()
        source_url = storage.save(tenant_id, project_id, filename, path)
        job.source_url = source_url
        job.storage_provider = storage.provider_name
        chunk_count = ingest_document_file(file_path=path, tenant_id=tenant_id, project_id=project_id, source_url=source_url)
        job.status = "completed"
        logger.info("ingestion_completed", job_id=job.id, source_type="document", chunk_count=chunk_count)
    except Exception as exc:
        job.status = "failed"
        logger.exception("ingestion_failed", job_id=job.id, source_type="document")
        db.commit()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        path.unlink(missing_ok=True)

    db.commit()
    return IngestionStatusOut(job_id=job.id, status=job.status, source_name=job.source_name, source_type=job.source_type)


@router.post("/videos", response_model=IngestionStatusOut)
def ingest_videos(
    tenant_id: int = Form(...),
    project_id: int = Form(...),
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IngestionStatusOut:
    structlog.contextvars.bind_contextvars(user_id=current_user["id"], tenant_id=tenant_id, project_id=project_id)
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    path = _write_temp_file(file)
    filename = file.filename or path.name
    job = IngestionJob(tenant_id=tenant_id, project_id=project_id, source_type="video", source_name=filename, status="running")
    db.add(job)
    db.commit()
    db.refresh(job)
    logger.info("ingestion_started", job_id=job.id, source_type="video", source_name=job.source_name)

    try:
        storage = get_storage_provider()
        source_url = storage.save(tenant_id, project_id, filename, path)
        job.source_url = source_url
        job.storage_provider = storage.provider_name
        chunk_count = ingest_video_file(file_path=path, tenant_id=tenant_id, project_id=project_id, source_url=source_url)
        job.status = "completed"
        logger.info("ingestion_completed", job_id=job.id, source_type="video", chunk_count=chunk_count)
    except Exception as exc:
        job.status = "failed"
        logger.exception("ingestion_failed", job_id=job.id, source_type="video")
        db.commit()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        path.unlink(missing_ok=True)

    db.commit()
    return IngestionStatusOut(job_id=job.id, status=job.status, source_name=job.source_name, source_type=job.source_type)


@router.post("/emails", response_model=IngestionStatusOut)
def ingest_emails(
    tenant_id: int = Form(...),
    project_id: int = Form(...),
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IngestionStatusOut:
    structlog.contextvars.bind_contextvars(user_id=current_user["id"], tenant_id=tenant_id, project_id=project_id)
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    path = _write_temp_file(file)
    filename = file.filename or path.name
    job = IngestionJob(tenant_id=tenant_id, project_id=project_id, source_type="email", source_name=filename, status="running")
    db.add(job)
    db.commit()
    db.refresh(job)
    logger.info("ingestion_started", job_id=job.id, source_type="email", source_name=job.source_name)

    try:
        storage = get_storage_provider()
        source_url = storage.save(tenant_id, project_id, filename, path)
        job.source_url = source_url
        job.storage_provider = storage.provider_name
        chunk_count = ingest_email_file(file_path=path, tenant_id=tenant_id, project_id=project_id, source_url=source_url)
        job.status = "completed"
        logger.info("ingestion_completed", job_id=job.id, source_type="email", chunk_count=chunk_count)
    except Exception as exc:
        job.status = "failed"
        logger.exception("ingestion_failed", job_id=job.id, source_type="email")
        db.commit()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        path.unlink(missing_ok=True)

    db.commit()
    return IngestionStatusOut(job_id=job.id, status=job.status, source_name=job.source_name, source_type=job.source_type)


@router.get("/jobs", response_model=list[IngestionJobOut])
def list_ingestion_jobs(
    tenant_id: int,
    project_id: int | None = None,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[IngestionJobOut]:
    structlog.contextvars.bind_contextvars(user_id=current_user["id"], tenant_id=tenant_id, project_id=project_id)
    logger.info("list_ingestion_jobs_request", tenant_id=tenant_id, project_id=project_id)
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    query = select(IngestionJob).where(IngestionJob.tenant_id == tenant_id)
    if project_id:
        query = query.where(IngestionJob.project_id == project_id)
    query = query.order_by(IngestionJob.created_at.desc())
    jobs = db.scalars(query).all()
    logger.info("list_ingestion_jobs_response", job_count=len(jobs))
    return [IngestionJobOut.model_validate(job) for job in jobs]


@router.get("/status/{job_id}", response_model=IngestionStatusOut)
def ingestion_status(job_id: int, db: Session = Depends(get_db)) -> IngestionStatusOut:
    logger.info("ingestion_status_request", job_id=job_id)
    job = db.scalar(select(IngestionJob).where(IngestionJob.id == job_id))
    if job is None:
        logger.warning("ingestion_status_not_found", job_id=job_id)
        raise HTTPException(status_code=404, detail="Job not found")
    logger.info("ingestion_status_response", job_id=job.id, status=job.status)
    return IngestionStatusOut(job_id=job.id, status=job.status, source_name=job.source_name, source_type=job.source_type)
