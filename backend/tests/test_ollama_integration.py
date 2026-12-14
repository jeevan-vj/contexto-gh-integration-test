"""Integration tests for Ollama LLM provider.

These tests require Ollama to be running locally with models pulled:
- ollama pull llama3.2:1b (or configured chat model)
- ollama pull nomic-embed-text (or configured embedding model)
"""

import os

import pytest

os.environ["LLM_PROVIDER"] = "ollama"
os.environ["EMBEDDING_PROVIDER"] = "ollama"
os.environ["OLLAMA_BASE_URL"] = "http://localhost:11434"
os.environ["OLLAMA_CHAT_MODEL"] = "llama3.2:1b"
os.environ["OLLAMA_EMBEDDING_MODEL"] = "nomic-embed-text"

from app.config import get_settings
from app.llm.factory import get_chat_llm, get_embeddings


def is_ollama_running() -> bool:
    """Check if Ollama server is accessible."""
    import httpx
    try:
        response = httpx.get("http://localhost:11434/api/tags", timeout=5)
        return response.status_code == 200
    except Exception:
        return False


@pytest.fixture(scope="module")
def ollama_available():
    """Skip tests if Ollama is not running."""
    if not is_ollama_running():
        pytest.skip("Ollama is not running - skipping integration tests")


class TestOllamaEmbeddings:
    def test_embed_single_query(self, ollama_available):
        """Test embedding a single query."""
        get_settings.cache_clear()
        embeddings = get_embeddings()
        
        result = embeddings.embed_query("How do I configure authentication?")
        
        assert isinstance(result, list)
        assert len(result) > 0
        assert all(isinstance(x, float) for x in result)
        print(f"Embedding dimension: {len(result)}")

    def test_embed_multiple_documents(self, ollama_available):
        """Test embedding multiple documents."""
        get_settings.cache_clear()
        embeddings = get_embeddings()
        
        docs = [
            "Authentication guide for the API",
            "How to set up OAuth2 tokens",
            "Security best practices",
        ]
        results = embeddings.embed_documents(docs)
        
        assert len(results) == 3
        assert all(len(r) == len(results[0]) for r in results)
        print(f"Embedded {len(docs)} documents, dimension: {len(results[0])}")


class TestOllamaChat:
    def test_simple_chat_response(self, ollama_available):
        """Test getting a chat response."""
        get_settings.cache_clear()
        llm = get_chat_llm(temperature=0.1)
        
        response = llm.invoke("Say 'Hello' and nothing else.")
        
        assert response.content is not None
        assert len(response.content) > 0
        print(f"Response: {response.content[:100]}...")

    def test_json_response(self, ollama_available):
        """Test getting a JSON-formatted response (synthesis-like)."""
        get_settings.cache_clear()
        llm = get_chat_llm(temperature=0.1)
        
        prompt = """Return a JSON object with exactly these keys: answer, confidence.
Example: {"answer": "test", "confidence": 0.9}
Question: What is 2+2?"""
        
        response = llm.invoke(prompt)
        
        assert response.content is not None
        print(f"JSON Response: {response.content[:200]}...")


class TestOllamaWithAgentState:
    def test_retrieval_flow(self, ollama_available):
        """Test the retrieval node pattern with Ollama embeddings."""
        get_settings.cache_clear()
        embeddings = get_embeddings()
        
        query = "How do I configure authentication for the API?"
        query_vector = embeddings.embed_query(query)
        
        assert len(query_vector) == 768  # nomic-embed-text dimension
        print(f"Query vector dimension: {len(query_vector)}")

    def test_synthesis_flow(self, ollama_available):
        """Test the synthesis node pattern with Ollama chat."""
        import json
        get_settings.cache_clear()
        llm = get_chat_llm(temperature=0.1)
        
        evidence = [
            {"source_name": "auth_guide.pdf", "snippet": "OAuth2 is configured via environment variables."},
        ]
        
        prompt = (
            "You are a support knowledge synthesis agent. "
            "Return strict JSON with keys answer, confidence, citations. "
            "Use citations only from given evidence. "
            f"Question: How to configure auth?\n"
            f"Evidence: {json.dumps(evidence)}"
        )
        
        response = llm.invoke(prompt)
        content = response.content
        
        assert content is not None
        print(f"Synthesis response: {content[:300]}...")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
