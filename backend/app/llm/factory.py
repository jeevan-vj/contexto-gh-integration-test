from __future__ import annotations

from typing import TypedDict

import httpx
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel

from app.config import Settings, get_settings

SUPPORTED_LLM_PROVIDERS = (
    "openai", "ollama", "anthropic", "azure_openai",
    "bedrock", "gemini", "groq", "generic_openai",
)

SUPPORTED_EMBEDDING_PROVIDERS = (
    "openai", "ollama", "azure_openai",
    "bedrock", "gemini", "generic_openai",
)

VISION_CAPABLE_PROVIDERS = frozenset({
    "openai", "anthropic", "gemini", "azure_openai", "generic_openai",
})

_CHAT_MODEL_FIELD: dict[str, str] = {
    "openai": "openai_chat_model",
    "ollama": "ollama_chat_model",
    "anthropic": "anthropic_chat_model",
    "azure_openai": "azure_openai_chat_deployment",
    "bedrock": "aws_bedrock_chat_model",
    "gemini": "gemini_chat_model",
    "groq": "groq_chat_model",
    "generic_openai": "generic_openai_chat_model",
}

_PROVIDER_LABELS: dict[str, str] = {
    "openai": "OpenAI",
    "ollama": "Ollama",
    "anthropic": "Anthropic",
    "azure_openai": "Azure OpenAI",
    "bedrock": "AWS Bedrock",
    "gemini": "Google Gemini",
    "groq": "Groq",
    "generic_openai": "OpenAI Compatible",
}


class ModelOption(TypedDict):
    id: str
    provider: str
    model: str
    label: str
    is_default: bool


def get_chat_llm(settings: Settings | None = None, temperature: float = 0.1) -> BaseChatModel:
    """Get chat LLM based on configured provider."""
    if settings is None:
        settings = get_settings()

    provider = settings.llm_provider.lower()
    timeout = settings.llm_request_timeout_seconds
    retries = settings.llm_max_retries

    match provider:
        case "openai":
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(
                model=settings.openai_chat_model,
                api_key=settings.openai_api_key,
                temperature=temperature,
                timeout=timeout,
                max_retries=retries,
            )
        case "ollama":
            from langchain_ollama import ChatOllama

            return ChatOllama(
                model=settings.ollama_chat_model,
                base_url=settings.ollama_base_url,
                temperature=temperature,
                client_kwargs={"timeout": timeout},
            )
        case "anthropic":
            from langchain_anthropic import ChatAnthropic

            return ChatAnthropic(
                model=settings.anthropic_chat_model,
                api_key=settings.anthropic_api_key,
                temperature=temperature,
                default_request_timeout=timeout,
                max_retries=retries,
            )
        case "azure_openai":
            from langchain_openai import AzureChatOpenAI

            return AzureChatOpenAI(
                azure_endpoint=settings.azure_openai_endpoint,
                azure_deployment=settings.azure_openai_chat_deployment,
                api_version=settings.azure_openai_api_version,
                api_key=settings.azure_openai_api_key,
                temperature=temperature,
                timeout=timeout,
                max_retries=retries,
            )
        case "bedrock":
            from botocore.config import Config as BotoConfig
            from langchain_aws import ChatBedrockConverse

            kwargs: dict = {
                "model_id": settings.aws_bedrock_chat_model,
                "region_name": settings.aws_bedrock_region,
                "temperature": temperature,
                "config": BotoConfig(
                    read_timeout=int(timeout),
                    retries={"max_attempts": retries + 1, "mode": "standard"},
                ),
            }
            if settings.aws_bedrock_profile:
                import boto3
                kwargs["client"] = boto3.Session(
                    profile_name=settings.aws_bedrock_profile,
                    region_name=settings.aws_bedrock_region,
                ).client("bedrock-runtime")
            return ChatBedrockConverse(**kwargs)
        case "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI

            return ChatGoogleGenerativeAI(
                model=settings.gemini_chat_model,
                google_api_key=settings.google_api_key,
                temperature=temperature,
                timeout=timeout,
                max_retries=retries,
            )
        case "groq":
            from langchain_groq import ChatGroq

            return ChatGroq(
                model=settings.groq_chat_model,
                api_key=settings.groq_api_key,
                temperature=temperature,
                request_timeout=timeout,
                max_retries=retries,
            )
        case "generic_openai":
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(
                base_url=settings.generic_openai_base_url,
                api_key=settings.generic_openai_api_key,
                model=settings.generic_openai_chat_model,
                temperature=temperature,
                timeout=timeout,
                max_retries=retries,
            )
        case _:
            supported = ", ".join(SUPPORTED_LLM_PROVIDERS)
            raise ValueError(
                f"Unknown LLM provider: {settings.llm_provider}. Supported: {supported}"
            )


def _embedding_model_name(settings: Settings, provider: str) -> str:
    match provider:
        case "openai":
            return settings.openai_embedding_model
        case "ollama":
            return settings.ollama_embedding_model
        case "azure_openai":
            return settings.azure_openai_embedding_deployment or settings.azure_openai_embedding_model
        case "bedrock":
            return settings.aws_bedrock_embedding_model
        case "gemini":
            return settings.gemini_embedding_model
        case "generic_openai":
            return settings.generic_openai_embedding_model
        case _:
            return "unknown"


def _create_embeddings(settings: Settings) -> Embeddings:
    """Instantiate embeddings for the configured provider (uncached)."""
    provider = settings.embedding_provider.lower()

    match provider:
        case "openai":
            from langchain_openai import OpenAIEmbeddings

            return OpenAIEmbeddings(
                model=settings.openai_embedding_model,
                api_key=settings.openai_api_key,
            )
        case "ollama":
            from langchain_ollama import OllamaEmbeddings

            return OllamaEmbeddings(
                model=settings.ollama_embedding_model,
                base_url=settings.ollama_base_url,
            )
        case "azure_openai":
            from langchain_openai import AzureOpenAIEmbeddings

            return AzureOpenAIEmbeddings(
                azure_endpoint=settings.azure_openai_endpoint,
                azure_deployment=settings.azure_openai_embedding_deployment,
                api_version=settings.azure_openai_api_version,
                api_key=settings.azure_openai_api_key,
            )
        case "bedrock":
            from langchain_aws import BedrockEmbeddings

            kwargs: dict = {
                "model_id": settings.aws_bedrock_embedding_model,
                "region_name": settings.aws_bedrock_region,
            }
            if settings.aws_bedrock_profile:
                import boto3
                kwargs["client"] = boto3.Session(
                    profile_name=settings.aws_bedrock_profile,
                    region_name=settings.aws_bedrock_region,
                ).client("bedrock-runtime")
            return BedrockEmbeddings(**kwargs)
        case "gemini":
            from langchain_google_genai import GoogleGenerativeAIEmbeddings

            return GoogleGenerativeAIEmbeddings(
                model=settings.gemini_embedding_model,
                google_api_key=settings.google_api_key,
            )
        case "generic_openai":
            from langchain_openai import OpenAIEmbeddings

            return OpenAIEmbeddings(
                base_url=settings.generic_openai_base_url,
                api_key=settings.generic_openai_api_key,
                model=settings.generic_openai_embedding_model,
            )
        case _:
            supported = ", ".join(SUPPORTED_EMBEDDING_PROVIDERS)
            raise ValueError(
                f"Unknown embedding provider: {settings.embedding_provider}. Supported: {supported}"
            )


def get_embeddings(settings: Settings | None = None) -> Embeddings:
    """Get embeddings model based on configured provider (optional query cache)."""
    if settings is None:
        settings = get_settings()

    inner = _create_embeddings(settings)
    if not settings.embedding_cache_enabled:
        return inner

    from app.llm.embedding_cache import CachedEmbeddings

    provider = settings.embedding_provider.lower()
    model = _embedding_model_name(settings, provider)
    return CachedEmbeddings(
        inner,
        provider=provider,
        model=model,
        ttl_seconds=settings.embedding_cache_ttl_seconds,
        max_entries=settings.embedding_cache_max_entries,
    )


def get_chat_llm_for_request(
    model_id: str | None = None,
    settings: Settings | None = None,
    temperature: float = 0.1,
) -> BaseChatModel:
    """Get chat LLM, optionally overriding the provider/model from a user request.

    model_id format: "{provider}/{model_name}", e.g. "anthropic/claude-sonnet-4-20250514"
    """
    if settings is None:
        settings = get_settings()
    if not model_id:
        return get_chat_llm(settings, temperature)

    provider, _, model_name = model_id.partition("/")
    if not model_name or provider not in SUPPORTED_LLM_PROVIDERS:
        return get_chat_llm(settings, temperature)

    overrides: dict[str, str] = {"llm_provider": provider}
    model_field = _CHAT_MODEL_FIELD.get(provider)
    if model_field:
        overrides[model_field] = model_name

    patched = settings.model_copy(update=overrides)
    return get_chat_llm(patched, temperature)


def _probe_ollama_models(base_url: str) -> list[str]:
    """Probe Ollama for locally available models."""
    try:
        resp = httpx.get(f"{base_url}/api/tags", timeout=2.0)
        if resp.status_code == 200:
            data = resp.json()
            return [m["name"] for m in data.get("models", [])]
    except Exception:
        pass
    return []


def _make_label(model: str, provider: str) -> str:
    """Generate a human-readable label for a model."""
    provider_label = _PROVIDER_LABELS.get(provider, provider.title())
    model_short = model.split("/")[-1].split(":")[0]
    model_short = model_short.replace("-", " ").replace("_", " ").title()
    return f"{model_short} ({provider_label})"


def _configured_model_matches(configured: str, available: str) -> bool:
    """Match config model names to provider tags (e.g. qwen3.5 ↔ qwen3.5:latest)."""
    if not configured or not available:
        return False
    if configured == available:
        return True
    configured_base = configured.split(":")[0]
    available_base = available.split(":")[0]
    return configured_base == available_base


def get_available_chat_models(settings: Settings | None = None) -> list[ModelOption]:
    """Return list of chat models that have credentials configured.

    For Ollama, probes the local server to list pulled models.
    """
    if settings is None:
        settings = get_settings()

    default_provider = settings.llm_provider.lower()
    default_model_field = _CHAT_MODEL_FIELD.get(default_provider)
    default_model = getattr(settings, default_model_field, "") if default_model_field else ""

    models: list[ModelOption] = []

    def _add(provider: str, model: str) -> None:
        is_default = provider == default_provider and _configured_model_matches(default_model, model)
        models.append(ModelOption(
            id=f"{provider}/{model}",
            provider=provider,
            model=model,
            label=_make_label(model, provider),
            is_default=is_default,
        ))

    if settings.openai_api_key:
        _add("openai", settings.openai_chat_model)

    if settings.ollama_base_url:
        ollama_models = _probe_ollama_models(settings.ollama_base_url)
        if ollama_models:
            for m in ollama_models:
                _add("ollama", m)
        else:
            _add("ollama", settings.ollama_chat_model)

    if settings.anthropic_api_key:
        _add("anthropic", settings.anthropic_chat_model)

    if settings.azure_openai_api_key and settings.azure_openai_endpoint:
        _add("azure_openai", settings.azure_openai_chat_deployment)

    _add("bedrock", settings.aws_bedrock_chat_model)

    if settings.google_api_key:
        _add("gemini", settings.gemini_chat_model)

    if settings.groq_api_key:
        _add("groq", settings.groq_chat_model)

    if settings.generic_openai_base_url and settings.generic_openai_api_key:
        _add("generic_openai", settings.generic_openai_chat_model)

    if not any(m["is_default"] for m in models) and models:
        preferred = next((m for m in models if m["provider"] == default_provider), models[0])
        for m in models:
            m["is_default"] = m["id"] == preferred["id"]

    return models
