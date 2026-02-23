from abc import ABC, abstractmethod
from pathlib import Path


class DocumentStorage(ABC):
    """Abstract base class for document storage providers."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return the name of the storage provider (e.g., 'local', 's3', 'azure')."""

    @abstractmethod
    def save(self, tenant_id: int, project_id: int, filename: str, file_path: Path) -> str:
        """
        Save a document to storage.

        Args:
            tenant_id: The tenant ID owning the document.
            project_id: The project ID the document belongs to.
            filename: The original filename.
            file_path: Path to the temporary file to save.

        Returns:
            A URL or path that can be used to retrieve the document.
        """

    @abstractmethod
    def delete(self, tenant_id: int, project_id: int, filename: str) -> bool:
        """
        Delete a document from storage.

        Args:
            tenant_id: The tenant ID owning the document.
            project_id: The project ID the document belongs to.
            filename: The filename to delete.

        Returns:
            True if deletion was successful, False otherwise.
        """

    @abstractmethod
    def get_path(self, tenant_id: int, project_id: int, filename: str) -> Path | None:
        """
        Get the local filesystem path for a stored document.

        Args:
            tenant_id: The tenant ID owning the document.
            project_id: The project ID the document belongs to.
            filename: The filename to retrieve.

        Returns:
            The local Path to the file, or None if not applicable/found.
        """
