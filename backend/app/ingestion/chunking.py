"""Chunking strategies: recursive, sentence-aware, parent-child (C3/C5)."""

from __future__ import annotations

import re

from langchain_text_splitters import RecursiveCharacterTextSplitter


def chunk_text_recursive(text: str, *, chunk_size: int, chunk_overlap: int) -> list[str]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    return [c for c in splitter.split_text(text) if c.strip()]


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def chunk_text_sentence(text: str, *, chunk_size: int, chunk_overlap: int) -> list[str]:
    """Merge sentences into chunks up to chunk_size (C5)."""
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(text.strip()) if s.strip()]
    if not sentences:
        return []

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    def flush() -> None:
        nonlocal current, current_len
        if current:
            chunks.append(" ".join(current))
            current = []
            current_len = 0

    for sentence in sentences:
        parts = (
            chunk_text_recursive(sentence, chunk_size=chunk_size, chunk_overlap=0)
            if len(sentence) > chunk_size
            else [sentence]
        )
        for part in parts:
            sentence_len = len(part) + (1 if current else 0)
            if current and current_len + sentence_len > chunk_size:
                flush()
                if chunk_overlap > 0 and chunks:
                    tail = chunks[-1][-chunk_overlap:]
                    if tail.strip():
                        current = [tail.strip()]
                        current_len = len(current[0])
            current.append(part)
            current_len += sentence_len

    flush()
    return chunks


def expand_parent_child_chunks(
    chunks: list[dict],
    *,
    enabled: bool,
    summary_max_chars: int = 280,
) -> list[dict]:
    """Emit optional summary chunks linked to detail chunks via metadata (C3)."""
    if not enabled or not chunks:
        return chunks

    expanded: list[dict] = []
    for index, chunk in enumerate(chunks):
        meta = dict(chunk.get("metadata") or {})
        meta["chunk_kind"] = "detail"
        meta["detail_index"] = index
        expanded.append({**chunk, "metadata": meta})

        text = chunk.get("text", "").strip()
        if len(text) < 80:
            continue
        summary_text = text[:summary_max_chars].strip()
        if len(text) > summary_max_chars:
            summary_text += "…"
        summary_meta = {**meta, "chunk_kind": "summary", "detail_index": index}
        expanded.append({"text": summary_text, "metadata": summary_meta, **{k: v for k, v in chunk.items() if k not in ("text", "metadata")}})

    return expanded
