import sys
from unittest.mock import MagicMock, patch

import pytest

from app.config import Settings
from app.llm.factory import (
    _CHAT_MODEL_FIELD,
    SUPPORTED_EMBEDDING_PROVIDERS,
    SUPPORTED_LLM_PROVIDERS,
    VISION_CAPABLE_PROVIDERS,
    get_available_chat_models,
    get_chat_llm,
    get_chat_llm_for_request,
    get_embeddings,
)


def _settings(**overrides) -> Settings:
    defaults = {
        "openai_api_key": "sk-test",
        "anthropic_api_key": "sk-ant-test",
        "azure_openai_api_key": "az-test",
        "azure_openai_endpoint": "https://test.openai.azure.com/",
        "azure_openai_chat_deployment": "gpt-4o-mini",
        "azure_openai_embedding_deployment": "text-embedding-3-small",
        "google_api_key": "goog-test",
        "groq_api_key": "gsk-test",
        "generic_openai_base_url": "http://localhost:4000/v1",
        "generic_openai_api_key": "lm-test",
        "generic_openai_chat_model": "my-model",
        "generic_openai_embedding_model": "my-embed",
    }
    defaults.update(overrides)
    return Settings(**defaults)


_OPTIONAL_MODULES = (
    "langchain_anthropic",
    "langchain_aws",
    "langchain_google_genai",
    "langchain_groq",
    "boto3",
)


@pytest.fixture(autouse=True)
def _ensure_mock_modules(monkeypatch):
    """Inject stub modules for optional provider packages that may not be installed."""
    for mod_name in _OPTIONAL_MODULES:
        if mod_name not in sys.modules:
            monkeypatch.setitem(sys.modules, mod_name, MagicMock())


class TestGetChatLlm:
    def test_openai(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_openai.ChatOpenAI", mock_cls):
            s = _settings(llm_provider="openai")
            llm = get_chat_llm(s)
            mock_cls.assert_called_once()
            assert mock_cls.call_args.kwargs["model"] == s.openai_chat_model
            assert llm is mock_cls.return_value

    def test_ollama(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_ollama.ChatOllama", mock_cls):
            s = _settings(llm_provider="ollama")
            llm = get_chat_llm(s)
            mock_cls.assert_called_once()
            assert mock_cls.call_args.kwargs["model"] == s.ollama_chat_model
            assert llm is mock_cls.return_value

    def test_anthropic(self):
        mock_cls = MagicMock(return_value=MagicMock())
        sys.modules["langchain_anthropic"].ChatAnthropic = mock_cls
        s = _settings(llm_provider="anthropic")
        llm = get_chat_llm(s)
        mock_cls.assert_called_once()
        assert mock_cls.call_args.kwargs["model"] == s.anthropic_chat_model
        assert llm is mock_cls.return_value

    def test_azure_openai(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_openai.AzureChatOpenAI", mock_cls):
            s = _settings(llm_provider="azure_openai")
            llm = get_chat_llm(s)
            mock_cls.assert_called_once()
            assert mock_cls.call_args.kwargs["azure_endpoint"] == s.azure_openai_endpoint
            assert mock_cls.call_args.kwargs["azure_deployment"] == s.azure_openai_chat_deployment
            assert llm is mock_cls.return_value

    def test_bedrock(self):
        mock_cls = MagicMock(return_value=MagicMock())
        sys.modules["langchain_aws"].ChatBedrockConverse = mock_cls
        s = _settings(llm_provider="bedrock")
        llm = get_chat_llm(s)
        mock_cls.assert_called_once()
        assert mock_cls.call_args.kwargs["model_id"] == s.aws_bedrock_chat_model
        assert mock_cls.call_args.kwargs["region_name"] == s.aws_bedrock_region
        assert llm is mock_cls.return_value

    def test_bedrock_with_profile(self):
        mock_cls = MagicMock(return_value=MagicMock())
        sys.modules["langchain_aws"].ChatBedrockConverse = mock_cls
        mock_session = MagicMock()
        sys.modules["boto3"].Session = mock_session
        with patch.dict(sys.modules, {"boto3": sys.modules["boto3"]}):
            mock_client_instance = MagicMock()
            mock_session.return_value.client.return_value = mock_client_instance
            s = _settings(llm_provider="bedrock", aws_bedrock_profile="my-profile")
            llm = get_chat_llm(s)
            mock_session.assert_called_with(
                profile_name="my-profile", region_name=s.aws_bedrock_region,
            )
            assert mock_cls.call_args.kwargs["client"] is mock_client_instance
            assert llm is mock_cls.return_value

    def test_gemini(self):
        mock_cls = MagicMock(return_value=MagicMock())
        sys.modules["langchain_google_genai"].ChatGoogleGenerativeAI = mock_cls
        s = _settings(llm_provider="gemini")
        llm = get_chat_llm(s)
        mock_cls.assert_called_once()
        assert mock_cls.call_args.kwargs["model"] == s.gemini_chat_model
        assert llm is mock_cls.return_value

    def test_groq(self):
        mock_cls = MagicMock(return_value=MagicMock())
        sys.modules["langchain_groq"].ChatGroq = mock_cls
        s = _settings(llm_provider="groq")
        llm = get_chat_llm(s)
        mock_cls.assert_called_once()
        assert mock_cls.call_args.kwargs["model"] == s.groq_chat_model
        assert llm is mock_cls.return_value

    def test_generic_openai(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_openai.ChatOpenAI", mock_cls):
            s = _settings(llm_provider="generic_openai")
            llm = get_chat_llm(s)
            mock_cls.assert_called_once()
            assert mock_cls.call_args.kwargs["base_url"] == s.generic_openai_base_url
            assert mock_cls.call_args.kwargs["model"] == s.generic_openai_chat_model
            assert llm is mock_cls.return_value

    def test_unknown_provider_raises(self):
        s = _settings(llm_provider="doesnotexist")
        with pytest.raises(ValueError, match="Unknown LLM provider"):
            get_chat_llm(s)

    @pytest.mark.parametrize(
        ("provider", "target", "expected"),
        [
            ("openai", "langchain_openai.ChatOpenAI", {"timeout": 42.0, "max_retries": 3}),
            ("generic_openai", "langchain_openai.ChatOpenAI", {"timeout": 42.0, "max_retries": 3}),
            ("azure_openai", "langchain_openai.AzureChatOpenAI", {"timeout": 42.0, "max_retries": 3}),
            ("ollama", "langchain_ollama.ChatOllama", {"client_kwargs": {"timeout": 42.0}}),
            ("anthropic", "langchain_anthropic.ChatAnthropic", {"default_request_timeout": 42.0, "max_retries": 3}),
            ("groq", "langchain_groq.ChatGroq", {"request_timeout": 42.0, "max_retries": 3}),
            ("gemini", "langchain_google_genai.ChatGoogleGenerativeAI", {"timeout": 42.0, "max_retries": 3}),
        ],
    )
    def test_factory_passes_timeout_and_retries(self, provider, target, expected):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch(target, mock_cls, create=True):
            get_chat_llm(_settings(llm_provider=provider, llm_request_timeout_seconds=42.0, llm_max_retries=3))

        kwargs = mock_cls.call_args.kwargs
        for key, value in expected.items():
            assert kwargs[key] == value, key

    def test_bedrock_gets_botocore_timeout_and_retries(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_aws.ChatBedrockConverse", mock_cls, create=True):
            get_chat_llm(_settings(llm_provider="bedrock", llm_request_timeout_seconds=42.0, llm_max_retries=3))

        config = mock_cls.call_args.kwargs["config"]
        assert config.read_timeout == 42
        assert config.retries == {"max_attempts": 4, "mode": "standard"}

    def test_temperature_passed_through(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_openai.ChatOpenAI", mock_cls):
            s = _settings(llm_provider="openai")
            get_chat_llm(s, temperature=0.7)
            assert mock_cls.call_args.kwargs["temperature"] == 0.7


class TestGetEmbeddings:
    def test_openai(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_openai.OpenAIEmbeddings", mock_cls):
            s = _settings(embedding_provider="openai")
            emb = get_embeddings(s)
            mock_cls.assert_called_once()
            assert mock_cls.call_args.kwargs["model"] == s.openai_embedding_model
            assert emb is mock_cls.return_value

    def test_ollama(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_ollama.OllamaEmbeddings", mock_cls):
            s = _settings(embedding_provider="ollama")
            emb = get_embeddings(s)
            mock_cls.assert_called_once()
            assert emb is mock_cls.return_value

    def test_azure_openai(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_openai.AzureOpenAIEmbeddings", mock_cls):
            s = _settings(embedding_provider="azure_openai")
            emb = get_embeddings(s)
            mock_cls.assert_called_once()
            assert mock_cls.call_args.kwargs["azure_endpoint"] == s.azure_openai_endpoint
            assert emb is mock_cls.return_value

    def test_bedrock(self):
        mock_cls = MagicMock(return_value=MagicMock())
        sys.modules["langchain_aws"].BedrockEmbeddings = mock_cls
        s = _settings(embedding_provider="bedrock")
        emb = get_embeddings(s)
        mock_cls.assert_called_once()
        assert mock_cls.call_args.kwargs["model_id"] == s.aws_bedrock_embedding_model
        assert emb is mock_cls.return_value

    def test_gemini(self):
        mock_cls = MagicMock(return_value=MagicMock())
        sys.modules["langchain_google_genai"].GoogleGenerativeAIEmbeddings = mock_cls
        s = _settings(embedding_provider="gemini")
        emb = get_embeddings(s)
        mock_cls.assert_called_once()
        assert mock_cls.call_args.kwargs["model"] == s.gemini_embedding_model
        assert emb is mock_cls.return_value

    def test_generic_openai(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_openai.OpenAIEmbeddings", mock_cls):
            s = _settings(embedding_provider="generic_openai")
            emb = get_embeddings(s)
            mock_cls.assert_called_once()
            assert mock_cls.call_args.kwargs["base_url"] == s.generic_openai_base_url
            assert mock_cls.call_args.kwargs["model"] == s.generic_openai_embedding_model
            assert emb is mock_cls.return_value

    def test_unknown_provider_raises(self):
        s = _settings(embedding_provider="doesnotexist")
        with pytest.raises(ValueError, match="Unknown embedding provider"):
            get_embeddings(s)


class TestProviderConstants:
    def test_all_llm_providers_listed(self):
        assert len(SUPPORTED_LLM_PROVIDERS) == 8

    def test_all_embedding_providers_listed(self):
        assert len(SUPPORTED_EMBEDDING_PROVIDERS) == 6

    def test_vision_capable_is_subset_of_llm(self):
        assert VISION_CAPABLE_PROVIDERS.issubset(set(SUPPORTED_LLM_PROVIDERS))

    def test_groq_not_in_embedding_providers(self):
        assert "groq" not in SUPPORTED_EMBEDDING_PROVIDERS

    def test_anthropic_not_in_embedding_providers(self):
        assert "anthropic" not in SUPPORTED_EMBEDDING_PROVIDERS


class TestGetChatLlmForRequest:
    def test_none_model_id_uses_default(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_openai.ChatOpenAI", mock_cls):
            s = _settings(llm_provider="openai")
            llm = get_chat_llm_for_request(None, s)
            mock_cls.assert_called_once()
            assert mock_cls.call_args.kwargs["model"] == s.openai_chat_model
            assert llm is mock_cls.return_value

    def test_empty_model_id_uses_default(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_openai.ChatOpenAI", mock_cls):
            s = _settings(llm_provider="openai")
            llm = get_chat_llm_for_request("", s)
            mock_cls.assert_called_once()
            assert llm is mock_cls.return_value

    def test_override_provider_and_model(self):
        mock_cls = MagicMock(return_value=MagicMock())
        sys.modules["langchain_anthropic"].ChatAnthropic = mock_cls
        s = _settings(llm_provider="openai")
        llm = get_chat_llm_for_request("anthropic/claude-3-opus", s)
        mock_cls.assert_called_once()
        assert mock_cls.call_args.kwargs["model"] == "claude-3-opus"
        assert llm is mock_cls.return_value

    def test_invalid_model_id_format_uses_default(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_openai.ChatOpenAI", mock_cls):
            s = _settings(llm_provider="openai")
            llm = get_chat_llm_for_request("no-slash-here", s)
            mock_cls.assert_called_once()
            assert mock_cls.call_args.kwargs["model"] == s.openai_chat_model
            assert llm is mock_cls.return_value

    def test_unknown_provider_in_model_id_uses_default(self):
        mock_cls = MagicMock(return_value=MagicMock())
        with patch("langchain_openai.ChatOpenAI", mock_cls):
            s = _settings(llm_provider="openai")
            llm = get_chat_llm_for_request("unknown_provider/some-model", s)
            mock_cls.assert_called_once()
            assert mock_cls.call_args.kwargs["model"] == s.openai_chat_model
            assert llm is mock_cls.return_value

    def test_temperature_passed_through(self):
        mock_cls = MagicMock(return_value=MagicMock())
        sys.modules["langchain_groq"].ChatGroq = mock_cls
        s = _settings(llm_provider="openai")
        get_chat_llm_for_request("groq/llama-3.3-70b", s, temperature=0.9)
        assert mock_cls.call_args.kwargs["temperature"] == 0.9


class TestGetAvailableModels:
    def test_returns_openai_when_key_set(self):
        s = _settings(llm_provider="openai", openai_api_key="sk-test")
        s = s.model_copy(update={"ollama_base_url": ""})
        with patch("app.llm.factory._probe_ollama_models", return_value=[]):
            models = get_available_chat_models(s)
        openai_models = [m for m in models if m["provider"] == "openai"]
        assert len(openai_models) == 1
        assert openai_models[0]["model"] == s.openai_chat_model

    def test_returns_ollama_models_from_probe(self):
        s = _settings(llm_provider="ollama", openai_api_key="")
        with patch("app.llm.factory._probe_ollama_models", return_value=["llama3", "mistral"]):
            models = get_available_chat_models(s)
        ollama_models = [m for m in models if m["provider"] == "ollama"]
        assert len(ollama_models) == 2
        assert ollama_models[0]["model"] == "llama3"
        assert ollama_models[1]["model"] == "mistral"

    def test_default_model_marked(self):
        s = _settings(llm_provider="openai", openai_chat_model="gpt-4o")
        with patch("app.llm.factory._probe_ollama_models", return_value=[]):
            models = get_available_chat_models(s)
        default_models = [m for m in models if m.get("is_default")]
        assert len(default_models) == 1
        assert default_models[0]["provider"] == "openai"
        assert default_models[0]["model"] == "gpt-4o"

    def test_bedrock_always_included(self):
        s = _settings(llm_provider="openai", openai_api_key="")
        s = s.model_copy(update={"ollama_base_url": ""})
        with patch("app.llm.factory._probe_ollama_models", return_value=[]):
            models = get_available_chat_models(s)
        bedrock_models = [m for m in models if m["provider"] == "bedrock"]
        assert len(bedrock_models) == 1

    def test_model_id_format(self):
        s = _settings(llm_provider="anthropic")
        with patch("app.llm.factory._probe_ollama_models", return_value=[]):
            models = get_available_chat_models(s)
        anthropic_models = [m for m in models if m["provider"] == "anthropic"]
        assert len(anthropic_models) == 1
        assert anthropic_models[0]["id"] == f"anthropic/{s.anthropic_chat_model}"


class TestChatModelFieldMapping:
    def test_all_providers_have_field_mapping(self):
        for provider in SUPPORTED_LLM_PROVIDERS:
            assert provider in _CHAT_MODEL_FIELD, f"Missing field mapping for {provider}"
