import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

import structlog
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.config import get_settings
from app.errors import ContextoError
from app.indexing.source_identity import validate_source_key_component
from app.ingestion.async_ingest import should_queue_async_ingest
from app.ingestion.documents import ingest_document_file
from app.ingestion.email import ingest_email_file
from app.ingestion.source_code import ingest_source_directory
from app.ingestion.video import ingest_video_file
from app.logging import get_logger
from app.models.db import IngestionJob, ReindexJob
from app.models.schemas import (
    GitIngestRequest,
    IngestionJobOut,
    IngestionStatusOut,
    KgExtractionOut,
    ReindexStatusOut,
    TriggerKgExtractionRequest,
)
from app.security.rbac import INGEST_MINIMUM_ROLE, enforce_tenant_role
from app.security.tenant import enforce_tenant_access
from app.storage import get_storage_provider
from app.storage.path_safety import UnsafePathError, safe_extractall


def _require_valid_repo_identity(repo_name: str, repo_provider: str | None = None) -> None:
    try:
        validate_source_key_component("repo_name", repo_name)
        validate_source_key_component("repo_provider", repo_provider)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _require_ingest_role(tenant_id: int, current_user: dict) -> None:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    enforce_tenant_role(
        tenant_id=tenant_id,
        tenant_roles=current_user.get("tenant_roles", {}),
        minimum_role=INGEST_MINIMUM_ROLE,
    )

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
    _require_ingest_role(tenant_id, current_user)
    path = _write_temp_file(file)
    filename = file.filename or path.name
    file_size = path.stat().st_size
    settings = get_settings()
    queue_async = should_queue_async_ingest(file_size_bytes=file_size, settings=settings)
    job = IngestionJob(
        tenant_id=tenant_id,
        project_id=project_id,
        source_type="document",
        source_name=filename,
        status="queued" if queue_async else "running",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    logger.info("ingestion_started", job_id=job.id, source_type="document", source_name=job.source_name, queued=queue_async)

    try:
        storage = get_storage_provider()
        source_url = storage.save(tenant_id, project_id, filename, path)
        job.source_url = source_url
        job.storage_provider = storage.provider_name
        db.commit()

        if queue_async and settings.use_celery:
            from app.background.tasks.ingest import process_document_ingest  # noqa: PLC0415

            process_document_ingest.delay(job.id)
            logger.info("ingestion_queued", job_id=job.id)
            return IngestionStatusOut(
                job_id=job.id,
                status=job.status,
                source_name=job.source_name,
                source_type=job.source_type,
            )

        chunk_count = ingest_document_file(
            file_path=path,
            tenant_id=tenant_id,
            project_id=project_id,
            source_url=source_url,
            source_name=filename,
        )
        job.status = "completed"
        logger.info("ingestion_completed", job_id=job.id, source_type="document", chunk_count=chunk_count)
    except ContextoError:
        raise
    except UnsafePathError as exc:
        job.status = "failed"
        logger.warning("ingestion_unsafe_path", job_id=job.id, error=str(exc))
        db.commit()
        raise HTTPException(status_code=400, detail="Unsafe document path") from exc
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
    _require_ingest_role(tenant_id, current_user)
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
    _require_ingest_role(tenant_id, current_user)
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
    _require_ingest_role(tenant_id, current_user)
    _require_valid_repo_identity(repo_name)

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
            safe_extractall(zf, extract_dir)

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
    except UnsafePathError as exc:
        job.status = "failed"
        logger.warning("ingestion_zip_slip_rejected", job_id=job.id, error=str(exc))
        db.commit()
        raise HTTPException(status_code=400, detail="Unsafe zip member path") from exc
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
    """Owner-qualified repo path from a git URL (`acme/api`, `group/sub/project`)."""
    path = urlsplit(repo_url.strip()).path.strip("/").removesuffix(".git")
    segments = [unquote(segment) for segment in path.split("/") if segment and segment != "_git"]
    return "/".join(segments) or "repo"


def _derive_repo_provider(repo_url: str) -> str:
    """Lower-case host of a git URL, without credentials or port."""
    return urlsplit(repo_url.strip()).hostname or "git"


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
    repo_provider = _derive_repo_provider(repo_url)
    _require_valid_repo_identity(repo_name, repo_provider)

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
            ["git", "clone", "--depth", "1", repo_url, str(clone_dir / "repo")],
            capture_output=True,
            text=True,
            timeout=GIT_CLONE_TIMEOUT_SECONDS,
        )
        if result.returncode != 0:
            stderr = result.stderr.strip()
            logger.warning("git_clone_failed", repo_url=repo_url, stderr=stderr)
            raise HTTPException(status_code=400, detail=f"Git clone failed: {stderr[:300]}")

        source_root = clone_dir / "repo"
        source_url_prefix = _build_github_blob_prefix(repo_url)

        chunk_count = ingest_source_directory(
            dir_path=source_root,
            tenant_id=payload.tenant_id,
            project_id=payload.project_id,
            repo_name=repo_name,
            source_url_prefix=source_url_prefix,
            repo_provider=repo_provider,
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


@router.post("/trigger-kg-extraction", response_model=KgExtractionOut)
def trigger_kg_extraction(
    payload: TriggerKgExtractionRequest,
    current_user: dict = Depends(get_current_user),
) -> KgExtractionOut:
    """Trigger synchronous KG extraction for a source. For E2E testing when Celery is not used.

    Requires KG_TEST_ENDPOINT_ENABLED=true in config.
    """
    settings = get_settings()
    if not settings.kg_test_endpoint_enabled:
        raise HTTPException(status_code=404, detail="Endpoint not enabled")
    enforce_tenant_access(payload.tenant_id, current_user["tenant_ids"])

    from app.background.tasks.kg import process_kg_extraction_sync  # noqa: PLC0415

    result = process_kg_extraction_sync(
        tenant_id=payload.tenant_id,
        project_id=payload.project_id,
        source_name=payload.source_name,
        source_type=payload.source_type,
    )
    return KgExtractionOut(
        status=result["status"],
        chunks_processed=result.get("chunks_processed", 0),
        entities_created=result.get("entities_created", 0),
        relations_created=result.get("relations_created", 0),
    )


@router.get("/jobs", response_model=list[IngestionJobOut])
def list_ingestion_jobs(
    tenant_id: int,
    project_id: int | None = None,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[IngestionJobOut]:
    structlog.contextvars.bind_contextvars(user_id=current_user["id"], tenant_id=tenant_id, project_id=project_id)
    logger.info("list_ingestion_jobs_request", tenant_id=tenant_id, project_id=project_id)
    _require_ingest_role(tenant_id, current_user)
    query = select(IngestionJob).where(IngestionJob.tenant_id == tenant_id)
    if project_id:
        query = query.where(IngestionJob.project_id == project_id)
    query = query.order_by(IngestionJob.created_at.desc())
    jobs = db.scalars(query).all()
    logger.info("list_ingestion_jobs_response", job_count=len(jobs))
    return [IngestionJobOut.model_validate(job) for job in jobs]


@router.get("/status/{job_id}", response_model=IngestionStatusOut)
def ingestion_status(
    job_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IngestionStatusOut:
    logger.info("ingestion_status_request", job_id=job_id, user_id=current_user["id"])
    job = db.scalar(select(IngestionJob).where(IngestionJob.id == job_id))
    if job is None:
        logger.warning("ingestion_status_not_found", job_id=job_id)
        raise HTTPException(status_code=404, detail="Job not found")
    enforce_tenant_access(job.tenant_id, current_user["tenant_ids"])
    logger.info("ingestion_status_response", job_id=job.id, status=job.status)
    return IngestionStatusOut(job_id=job.id, status=job.status, source_name=job.source_name, source_type=job.source_type)


@router.post("/reindex", response_model=ReindexStatusOut)
def trigger_reindex(
    tenant_id: int,
    project_id: int | None = None,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReindexStatusOut:
    """Queue re-embed of all completed document sources for a tenant/project (E3)."""
    _require_ingest_role(tenant_id, current_user)
    job = ReindexJob(tenant_id=tenant_id, project_id=project_id, status="queued")
    db.add(job)
    db.commit()
    db.refresh(job)

    settings = get_settings()
    if settings.use_celery:
        from app.background.tasks.reindex import process_reindex_job  # noqa: PLC0415

        process_reindex_job.delay(job.id)
    else:
        from app.ingestion.reindex import run_reindex_sync  # noqa: PLC0415

        run_reindex_sync(job.id)
        db.refresh(job)

    return ReindexStatusOut(
        job_id=job.id,
        status=job.status,
        sources_total=job.sources_total,
        sources_done=job.sources_done,
        error_message=job.error_message,
    )


@router.get("/reindex/{job_id}", response_model=ReindexStatusOut)
def reindex_status(
    job_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReindexStatusOut:
    job = db.scalar(select(ReindexJob).where(ReindexJob.id == job_id))
    if job is None:
        raise HTTPException(status_code=404, detail="Reindex job not found")
    enforce_tenant_access(job.tenant_id, current_user["tenant_ids"])
    return ReindexStatusOut(
        job_id=job.id,
        status=job.status,
        sources_total=job.sources_total,
        sources_done=job.sources_done,
        error_message=job.error_message,
    )
