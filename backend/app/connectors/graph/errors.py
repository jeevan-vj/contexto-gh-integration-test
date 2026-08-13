"""Typed Microsoft Graph errors."""

from __future__ import annotations


class GraphError(Exception):
    status_code: int | None = None

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        self.status_code = status_code
        super().__init__(message)


class GraphAuthError(GraphError):
    """Permanent auth failure (401/403/invalid token)."""


class GraphConfigError(GraphError):
    """Missing or invalid connector credentials/configuration."""


class GraphRateLimitError(GraphError):
    """Retryable rate limit (429)."""


class GraphNotFoundError(GraphError):
    """Resource not found (404)."""
