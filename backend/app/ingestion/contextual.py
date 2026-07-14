"""Heuristic contextual prefixes for embedding (C2)."""

from __future__ import annotations

import re

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)


def build_context_prefix(
    *,
    source_name: str,
    source_type: str,
    metadata: dict | None = None,
    page: int | None = None,
    section_title: str | None = None,
) -> str:
    """Build a short context line prepended to chunk text for embedding."""
    meta = metadata or {}
    parts: list[str] = [f"Document: {source_name}", f"Type: {source_type.replace('_', ' ')}"]

    section = section_title or meta.get("section_title")
    if section:
        parts.append(f"Section: {section}")

    page_num = page if page is not None else meta.get("page")
    if page_num is not None:
        parts.append(f"Page: {page_num}")

    file_path = meta.get("file_path")
    if file_path and source_type == "source_code":
        parts.append(f"File: {file_path}")
        start = meta.get("start_line")
        end = meta.get("end_line")
        if start is not None and end is not None:
            parts.append(f"Lines {start}-{end}")

    return " | ".join(parts)


def contextualize_for_embedding(chunk_text: str, prefix: str) -> str:
    """Prepend context for vector embedding; raw chunk_text stays in payload."""
    prefix = prefix.strip()
    if not prefix:
        return chunk_text
    return f"{prefix}\n\n{chunk_text}"


def infer_markdown_section(document_text: str, chunk_text: str) -> str | None:
    """Return the nearest markdown heading above *chunk_text* in *document_text*."""
    needle = chunk_text.strip()[:80]
    if not needle:
        return None
    pos = document_text.find(needle)
    if pos < 0:
        pos = document_text.find(chunk_text.strip()[:40])
    if pos < 0:
        return None

    before = document_text[:pos]
    last_title: str | None = None
    for match in _HEADING_RE.finditer(before):
        last_title = match.group(2).strip()
    return last_title
