"""Health probes for chat and embedding providers."""

from __future__ import annotations

from app.config import Settings, get_settings
from app.llm.factory import SUPPORTED_EMBEDDING_PROVIDERS, _CHAT_MODEL_FIELD, _probe_ollama_models, get_embeddings
from app.vectordb.collections import _EMBEDDING_MODEL_FIELD
from app.vectordb.collections import get_embedding_dimension


def _embedding_model_name(settings: Settings) -> str:
    field = _EMBEDDING_MODEL_FIELD.get(settings.embedding_provider.lower())
    if field:
        return getattr(settings, field, "") or "unknown"
    return "unknown"


def _chat_model_name(settings: Settings) -> str:
    field = _CHAT_MODEL_FIELD.get(settings.llm_provider.lower())
    if field:
        return getattr(settings, field, "") or "unknown"
    return "unknown"


def _embedding_configured(settings: Settings) -> bool:
    provider = settings.embedding_provider.lower()
    match provider:
        case "openai":
            return bool(settings.openai_api_key)
        case "ollama":
            return bool(settings.ollama_base_url)
        case "azure_openai":
            return bool(settings.azure_openai_api_key and settings.azure_openai_endpoint)
        case "bedrock":
            return True
        case "gemini":
            return bool(settings.google_api_key)
        case "generic_openai":
            return bool(settings.generic_openai_base_url)
        case _:
            return False


def _chat_configured(settings: Settings) -> bool:
    provider = settings.llm_provider.lower()
    match provider:
        case "openai":
            return bool(settings.openai_api_key)
        case "ollama":
            return bool(settings.ollama_base_url)
        case "anthropic":
            return bool(settings.anthropic_api_key)
        case "azure_openai":
            return bool(settings.azure_openai_api_key and settings.azure_openai_endpoint)
        case "bedrock":
            return True
        case "gemini":
            return bool(settings.google_api_key)
        case "groq":
            return bool(settings.groq_api_key)
        case "generic_openai":
            return bool(settings.generic_openai_base_url)
        case _:
            return False


def probe_chat_health(settings: Settings | None = None) -> dict:
    if settings is None:
        settings = get_settings()
    provider = settings.llm_provider.lower()
    model = _chat_model_name(settings)
    if not _chat_configured(settings):
        return {"provider": provider, "model": model, "ok": False, "error": "not_configured"}
    if provider == "ollama" and not _probe_ollama_models(settings.ollama_base_url):
        return {"provider": provider, "model": model, "ok": False, "error": "ollama_unreachable"}
    return {"provider": provider, "model": model, "ok": True}


def probe_embedding_health(settings: Settings | None = None) -> dict:
    if settings is None:
        settings = get_settings()
    provider = settings.embedding_provider.lower()
    model = _embedding_model_name(settings)
    if provider not in SUPPORTED_EMBEDDING_PROVIDERS:
        return {"provider": provider, "model": model, "ok": False, "error": "unsupported_provider"}
    if not _embedding_configured(settings):
        return {"provider": provider, "model": model, "ok": False, "error": "not_configured"}

    try:
        dimension = get_embedding_dimension()
        embeddings = get_embeddings(settings)
        embeddings.embed_query("healthcheck")
        return {
            "provider": provider,
            "model": model,
            "ok": True,
            "dimension": dimension,
        }
    except Exception as exc:
        return {
            "provider": provider,
            "model": model,
            "ok": False,
            "error": str(exc)[:200],
        }
