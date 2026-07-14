"""Structured API errors (P2)."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse


class ContextoError(Exception):
    """Application error with stable code for clients."""

    def __init__(self, code: str, message: str, *, status_code: int = 400) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def error_response(code: str, message: str, status_code: int = 400) -> dict:
    return {"error": {"code": code, "message": message, "status_code": status_code}}


async def contexto_error_handler(_request: Request, exc: ContextoError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=error_response(exc.code, exc.message, exc.status_code),
    )
