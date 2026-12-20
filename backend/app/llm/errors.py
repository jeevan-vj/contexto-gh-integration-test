"""Map provider exceptions to stable, user-safe chat error codes.

Matching uses class names, HTTP status and AWS error codes so no provider SDK import
is needed. Messages are fixed strings and never include exception text.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ProviderErrorInfo:
    code: str
    retryable: bool
    message: str

    def as_dict(self) -> dict:
        return asdict(self)


QUOTA = ProviderErrorInfo(
    "PROVIDER_QUOTA", False, "The model provider account is out of quota. Ask an admin to check billing."
)
AUTH = ProviderErrorInfo(
    "PROVIDER_AUTH", False, "The model provider rejected Contexto's credentials. Ask an admin to check the API key."
)
RATE = ProviderErrorInfo(
    "PROVIDER_RATE_LIMITED", True, "The model provider is rate limiting requests. Try again shortly."
)
TIMEOUT = ProviderErrorInfo(
    "PROVIDER_TIMEOUT", True, "The model took too long to respond. Try again or pick a smaller model."
)
UNAVAILABLE = ProviderErrorInfo("PROVIDER_UNAVAILABLE", True, "The model provider is unreachable. Try again shortly.")
MODEL = ProviderErrorInfo(
    "PROVIDER_MODEL_UNAVAILABLE", False, "The selected model is not available. Pick another model."
)
GENERIC = ProviderErrorInfo("PIPELINE_ERROR", True, "Something went wrong while processing your question.")

_AUTH_NAMES = {"AuthenticationError", "PermissionDeniedError"}
_AUTH_AWS = {"AccessDeniedException", "UnrecognizedClientException", "ExpiredTokenException"}
_UNAVAILABLE_NAMES = {"APIConnectionError", "ConnectError", "ConnectionError", "ServiceUnavailableError"}


def _status(exc: BaseException) -> int | None:
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    return status if isinstance(status, int) else None


def _aws_code(exc: BaseException) -> str | None:
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return (response.get("Error") or {}).get("Code")
    return None


def classify_llm_error(exc: BaseException) -> ProviderErrorInfo:
    name = type(exc).__name__
    status = _status(exc)
    text = str(exc).lower()
    aws = _aws_code(exc) or ""
    if "insufficient_quota" in text or "quota" in aws.lower():
        return QUOTA
    if name in _AUTH_NAMES or status in (401, 403) or aws in _AUTH_AWS:
        return AUTH
    if name == "RateLimitError" or status == 429 or aws == "ThrottlingException":
        return RATE
    if "timeout" in name.lower() or status in (408, 504):
        return TIMEOUT
    if status == 404 or name == "NotFoundError" or ("model" in text and "not found" in text):
        return MODEL
    if name in _UNAVAILABLE_NAMES or isinstance(exc, ConnectionError) or status in (502, 503):
        return UNAVAILABLE
    return GENERIC
