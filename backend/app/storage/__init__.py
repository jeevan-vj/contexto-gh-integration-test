from app.config import get_settings
from app.storage.base import DocumentStorage
from app.storage.local import LocalStorage


def get_storage_provider() -> DocumentStorage:
    """
    Factory function to get the configured storage provider.

    Returns:
        A DocumentStorage implementation based on the configured storage_type.

    Raises:
        ValueError: If the configured storage_type is not supported.
    """
    settings = get_settings()
    storage_type = settings.storage_type.lower()

    if storage_type == "local":
        return LocalStorage()

    raise ValueError(f"Unsupported storage type: {storage_type}")


__all__ = ["DocumentStorage", "LocalStorage", "get_storage_provider"]
