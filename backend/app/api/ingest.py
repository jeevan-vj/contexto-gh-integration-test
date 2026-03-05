import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

import structlog
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.ingestion.documents import ingest_document_file
from app.ingestion.email import ingest_email_file
from app.ingestion.source_code import ingest_source_directory
from app.ingestion.video import ingest_video_file
from app.logging import get_logger
from app.models.db import IngestionJob
from app.models.schemas import GitIngestRequest, IngestionJobOut, IngestionStatusOut
from app.security.tenant import enforce_tenant_access
from app.storage import get_storage_provider

GIT_CLONE_TIMEOUT_SECONDS = 120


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


@router.post("/source-code", response_model=IngestionStatusOut)
def ingest_source_code(
    tenant_id: int = Form(...),
    project_id: int = Form(...),
    repo_name: str = Form("uploaded-repo"),
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IngestionStatusOut:
    structlog.contextvars.bind_contextvars(user_id=current_user["id"], tenant_id=tenant_id, project_id=project_id)
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])

    filename = file.filename or "source.zip"
    if not filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip archives are supported for source code ingestion")

    path = _write_temp_file(file)
    job = IngestionJob(tenant_id=tenant_id, project_id=project_id, source_type="source_code", source_name=repo_name, status="running")
    db.add(job)
    db.commit()
    db.refresh(job)
    logger.info("ingestion_started", job_id=job.id, source_type="source_code", source_name=repo_name)

    extract_dir = Path(tempfile.mkdtemp())
    try:
        with zipfile.ZipFile(path, "r") as zf:
            zf.extractall(extract_dir)

        # If zip has a single top-level directory, use that as the root
        top_items = list(extract_dir.iterdir())
        source_root = top_items[0] if len(top_items) == 1 and top_items[0].is_dir() else extract_dir

        storage = get_storage_provider()
        source_url = storage.save(tenant_id, project_id, filename, path)
        job.source_url = source_url
        job.storage_provider = storage.provider_name

        chunk_count = ingest_source_directory(
            dir_path=source_root,
            tenant_id=tenant_id,
            project_id=project_id,
            repo_name=repo_name,
            source_url_prefix=f"/api/documents/{tenant_id}/{project_id}",
        )
        job.status = "completed"
        logger.info("ingestion_completed", job_id=job.id, source_type="source_code", chunk_count=chunk_count)
    except zipfile.BadZipFile as exc:
        job.status = "failed"
        db.commit()
        raise HTTPException(status_code=400, detail="Invalid zip archive") from exc
    except Exception as exc:
        job.status = "failed"
        logger.exception("ingestion_failed", job_id=job.id, source_type="source_code")
        db.commit()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        path.unlink(missing_ok=True)
        shutil.rmtree(extract_dir, ignore_errors=True)

    db.commit()
    return IngestionStatusOut(job_id=job.id, status=job.status, source_name=job.source_name, source_type=job.source_type)


def _derive_repo_name(repo_url: str) -> str:
    """Extract a human-readable repo name from a git URL."""
    segment = repo_url.rstrip("/").rsplit("/", 1)[-1]
    if segment.endswith(".git"):
        segment = segment[:-4]
    return segment or "repo"


def _build_github_blob_prefix(repo_url: str) -> str:
    """Convert a GitHub/GitLab HTTPS URL to a blob link prefix for citations."""
    url = repo_url.rstrip("/")
    if url.endswith(".git"):
        url = url[:-4]
    return f"{url}/blob/HEAD"


@router.post("/source-code-git", response_model=IngestionStatusOut)
def ingest_source_code_git(
    payload: GitIngestRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IngestionStatusOut:
    structlog.contextvars.bind_contextvars(user_id=current_user["id"], tenant_id=payload.tenant_id, project_id=payload.project_id)
    enforce_tenant_access(payload.tenant_id, current_user["tenant_ids"])

    repo_url = payload.repo_url.strip()
    if not re.match(r"^https://", repo_url, re.IGNORECASE):
        raise HTTPException(status_code=400, detail="Only HTTPS git URLs are supported")

    repo_name = payload.repo_name.strip() or _derive_repo_name(repo_url)

    job = IngestionJob(
        tenant_id=payload.tenant_id,
        project_id=payload.project_id,
        source_type="source_code",
        source_name=repo_name,
        source_url=repo_url,
        status="running",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    logger.info("git_ingestion_started", job_id=job.id, repo_url=repo_url, repo_name=repo_name)

    clone_dir = Path(tempfile.mkdtemp())
    try:
        result = subprocess.run(
            ["git", "clone", "--depth", "1", repo_url, str(clone_dir / repo_name)],
            capture_output=True,
            text=True,
            timeout=GIT_CLONE_TIMEOUT_SECONDS,
        )
        if result.returncode != 0:
            stderr = result.stderr.strip()
            logger.warning("git_clone_failed", repo_url=repo_url, stderr=stderr)
            raise HTTPException(status_code=400, detail=f"Git clone failed: {stderr[:300]}")

        source_root = clone_dir / repo_name
        source_url_prefix = _build_github_blob_prefix(repo_url)

        chunk_count = ingest_source_directory(
            dir_path=source_root,
            tenant_id=payload.tenant_id,
            project_id=payload.project_id,
            repo_name=repo_name,
            source_url_prefix=source_url_prefix,
        )
        job.status = "completed"
        logger.info("git_ingestion_completed", job_id=job.id, repo_url=repo_url, chunk_count=chunk_count)
    except HTTPException:
        job.status = "failed"
        db.commit()
        raise
    except subprocess.TimeoutExpired:
        job.status = "failed"
        db.commit()
        raise HTTPException(status_code=400, detail=f"Git clone timed out after {GIT_CLONE_TIMEOUT_SECONDS}s — repository may be too large")
    except Exception as exc:
        job.status = "failed"
        logger.exception("git_ingestion_failed", job_id=job.id, repo_url=repo_url)
        db.commit()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        shutil.rmtree(clone_dir, ignore_errors=True)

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
