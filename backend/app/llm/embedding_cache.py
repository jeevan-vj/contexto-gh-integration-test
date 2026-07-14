"""TTL cache for query embeddings (E4)."""

from __future__ import annotations

import hashlib
import time
from collections import OrderedDict
from threading import Lock

from langchain_core.embeddings import Embeddings


def normalize_query_text(text: str) -> str:
    return " ".join(text.strip().lower().split())


def cache_key(query: str, *, provider: str, model: str) -> str:
    normalized = normalize_query_text(query)
    raw = f"{provider}:{model}:{normalized}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class CachedEmbeddings(Embeddings):
    """Wraps an Embeddings instance with a bounded in-memory TTL cache for embed_query."""

    def __init__(
        self,
        inner: Embeddings,
        *,
        provider: str,
        model: str,
        ttl_seconds: int = 300,
        max_entries: int = 512,
    ) -> None:
        self._inner = inner
        self._provider = provider
        self._model = model
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._cache: OrderedDict[str, tuple[list[float], float]] = OrderedDict()
        self._lock = Lock()

    def _get(self, key: str) -> list[float] | None:
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                return None
            vector, expires_at = entry
            if time.time() > expires_at:
                del self._cache[key]
                return None
            self._cache.move_to_end(key)
            return vector

    def _set(self, key: str, vector: list[float]) -> None:
        with self._lock:
            self._cache[key] = (vector, time.time() + self._ttl_seconds)
            self._cache.move_to_end(key)
            while len(self._cache) > self._max_entries:
                self._cache.popitem(last=False)

    def embed_query(self, text: str) -> list[float]:
        key = cache_key(text, provider=self._provider, model=self._model)
        cached = self._get(key)
        if cached is not None:
            return cached
        vector = self._inner.embed_query(text)
        self._set(key, vector)
        return vector

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._inner.embed_documents(texts)
