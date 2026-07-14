"""TDD: query embedding cache (E4)."""

import time
from unittest.mock import MagicMock

from app.llm.embedding_cache import CachedEmbeddings, cache_key, normalize_query_text


class TestNormalizeQuery:
    def test_lowercases_and_collapses_whitespace(self):
        assert normalize_query_text("  Payment   Timeout  ") == "payment timeout"


class TestCacheKey:
    def test_includes_provider_and_model(self):
        k1 = cache_key("Hello", provider="openai", model="text-embedding-3-small")
        k2 = cache_key("hello", provider="openai", model="text-embedding-3-small")
        k3 = cache_key("hello", provider="ollama", model="nomic-embed-text")
        assert k1 == k2
        assert k1 != k3


class TestCachedEmbeddings:
    def test_embed_query_hits_cache(self):
        inner = MagicMock()
        inner.embed_query.return_value = [0.1, 0.2]
        cached = CachedEmbeddings(inner, provider="openai", model="m1", ttl_seconds=60, max_entries=10)
        v1 = cached.embed_query("test query")
        v2 = cached.embed_query("test query")
        assert v1 == v2
        inner.embed_query.assert_called_once()

    def test_embed_documents_not_cached(self):
        inner = MagicMock()
        inner.embed_documents.return_value = [[0.1]]
        cached = CachedEmbeddings(inner, provider="openai", model="m1", ttl_seconds=60, max_entries=10)
        cached.embed_documents(["a", "b"])
        assert inner.embed_documents.call_count == 1

    def test_ttl_expires_entry(self):
        inner = MagicMock()
        inner.embed_query.return_value = [0.5]
        cached = CachedEmbeddings(inner, provider="openai", model="m1", ttl_seconds=1, max_entries=10)
        cached.embed_query("q")
        time.sleep(1.1)
        cached.embed_query("q")
        assert inner.embed_query.call_count == 2
