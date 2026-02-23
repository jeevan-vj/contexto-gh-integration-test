import shutil
from pathlib import Path

from app.config import get_settings
from app.storage.base import DocumentStorage


class LocalStorage(DocumentStorage):
    """Local filesystem storage provider."""

    @property
    def provider_name(self) -> str:
        return "local"

    def __init__(self, base_dir: str | None = None) -> None:
        settings = get_settings()
        self.base_dir = Path(base_dir or settings.local_storage_dir).resolve()

    def _get_storage_path(self, tenant_id: int, project_id: int, filename: str) -> Path:
        return self.base_dir / str(tenant_id) / str(project_id) / filename

    def save(self, tenant_id: int, project_id: int, filename: str, file_path: Path) -> str:
        dest = self._get_storage_path(tenant_id, project_id, filename)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file_path, dest)
        return f"/api/documents/{tenant_id}/{project_id}/{filename}"

    def delete(self, tenant_id: int, project_id: int, filename: str) -> bool:
        dest = self._get_storage_path(tenant_id, project_id, filename)
        if dest.exists():
            dest.unlink()
            return True
        return False

    def get_path(self, tenant_id: int, project_id: int, filename: str) -> Path | None:
        dest = self._get_storage_path(tenant_id, project_id, filename)
        return dest if dest.exists() else None
