from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from langchain_ollama import ChatOllama, OllamaEmbeddings
from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from app.config import Settings, get_settings


def get_chat_llm(settings: Settings | None = None, temperature: float = 0.1) -> BaseChatModel:
    """Get chat LLM based on configured provider."""
    if settings is None:
        settings = get_settings()

    match settings.llm_provider.lower():
        case "openai":
            return ChatOpenAI(
                model=settings.openai_chat_model,
                api_key=settings.openai_api_key,
                temperature=temperature,
            )
        case "ollama":
            return ChatOllama(
                model=settings.ollama_chat_model,
                base_url=settings.ollama_base_url,
                temperature=temperature,
            )
        case _:
            raise ValueError(f"Unknown LLM provider: {settings.llm_provider}. Supported: openai, ollama")


def get_embeddings(settings: Settings | None = None) -> Embeddings:
    """Get embeddings model based on configured provider."""
    if settings is None:
        settings = get_settings()

    match settings.embedding_provider.lower():
        case "openai":
            return OpenAIEmbeddings(
                model=settings.openai_embedding_model,
                api_key=settings.openai_api_key,
            )
        case "ollama":
            return OllamaEmbeddings(
                model=settings.ollama_embedding_model,
                base_url=settings.ollama_base_url,
            )
        case _:
            raise ValueError(f"Unknown embedding provider: {settings.embedding_provider}. Supported: openai, ollama")
