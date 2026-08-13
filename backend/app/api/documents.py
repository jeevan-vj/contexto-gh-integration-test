from pathlib import Path
from urllib.parse import unquote

import structlog
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app.api.deps import get_current_user
from app.logging import get_logger
from app.security.tenant import enforce_tenant_access
from app.storage import get_storage_provider
from app.storage.path_safety import UnsafePathError


router = APIRouter(prefix="/api/documents", tags=["documents"])
logger = get_logger(__name__)


@router.get("/{tenant_id}/{project_id}/{filename:path}")
def get_document(
    tenant_id: int,
    project_id: int,
    filename: str,
    current_user: dict = Depends(get_current_user),
) -> FileResponse:
    structlog.contextvars.bind_contextvars(
        user_id=current_user["id"],
        tenant_id=tenant_id,
        project_id=project_id,
    )
    logger.info("document_request", filename=filename)

    enforce_tenant_access(tenant_id, current_user["tenant_ids"])

    decoded_filename = unquote(filename)
    storage = get_storage_provider()
    try:
        file_path = storage.get_path(tenant_id, project_id, decoded_filename)
    except UnsafePathError as exc:
        logger.warning("document_unsafe_path", filename=decoded_filename, error=str(exc))
        raise HTTPException(status_code=400, detail="Unsafe document path") from exc

    if file_path is None or not file_path.exists():
        logger.warning("document_not_found", filename=decoded_filename)
        raise HTTPException(status_code=404, detail="Document not found")

    logger.info("document_served", filename=decoded_filename)
    return FileResponse(
        path=file_path,
        filename=Path(decoded_filename).name,
        media_type="application/octet-stream",
    )
