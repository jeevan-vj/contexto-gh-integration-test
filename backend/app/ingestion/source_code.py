"""Source code ingestion module.

Walks a directory of source files, splits them using language-aware chunking,
and upserts the resulting chunks into Qdrant with file-path and line-number metadata.
"""

import os
from pathlib import Path

from langchain_text_splitters import Language, RecursiveCharacterTextSplitter

from app.config import get_settings
from app.ingestion.common import upsert_chunks
from app.logging import get_logger

logger = get_logger(__name__)

UPLOAD_PROVIDER = "upload"

LANG_MAP: dict[str, Language] = {
    ".py": Language.PYTHON,
    ".js": Language.JS,
    ".ts": Language.TS,
    ".jsx": Language.JS,
    ".tsx": Language.TS,
    ".java": Language.JAVA,
    ".go": Language.GO,
    ".rs": Language.RUST,
    ".rb": Language.RUBY,
    ".cpp": Language.CPP,
    ".c": Language.C,
    ".cs": Language.CSHARP,
    ".php": Language.PHP,
    ".scala": Language.SCALA,
    ".swift": Language.SWIFT,
    ".kt": Language.KOTLIN,
}

SUPPORTED_EXTENSIONS: set[str] = set(LANG_MAP.keys()) | {
    ".md", ".txt", ".yaml", ".yml", ".json", ".toml", ".cfg", ".ini",
    ".sh", ".bash", ".dockerfile", ".tf", ".sql",
}

def _find_start_line(lines: list[str], chunk_text: str) -> int | None:
    """Find the 1-based line number where *chunk_text* begins in *lines*."""
    first_line = chunk_text.split("\n", 1)[0]
    if not first_line.strip():
        parts = chunk_text.split("\n")
        for part in parts:
            if part.strip():
                first_line = part
                break

    for idx, line in enumerate(lines):
        if first_line and first_line in line:
            candidate = "\n".join(lines[idx:])
            if candidate.startswith(chunk_text[:200]):
                return idx + 1
    return 1


def chunk_source_file(content: str, file_path: str, ext: str) -> list[dict]:
    """Split a single source file into chunks with line-number metadata."""
    settings = get_settings()
    chunk_size = settings.rag_chunk_size
    chunk_overlap = settings.rag_chunk_overlap
    lang = LANG_MAP.get(ext)
    if lang:
        splitter = RecursiveCharacterTextSplitter.from_language(
            language=lang, chunk_size=chunk_size, chunk_overlap=chunk_overlap,
        )
    else:
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size, chunk_overlap=chunk_overlap,
        )

    raw_chunks = splitter.split_text(content)
    lines = content.split("\n")

    chunks: list[dict] = []
    for chunk_text in raw_chunks:
        if not chunk_text.strip():
            continue
        start_line = _find_start_line(lines, chunk_text)
        end_line = (start_line + chunk_text.count("\n")) if start_line else None
        chunks.append({
            "text": chunk_text,
            "metadata": {
                "file_path": file_path,
                "start_line": start_line,
                "end_line": end_line,
                "language": ext.lstrip("."),
            },
        })
    return chunks


def ingest_source_file(
    *,
    file_path: Path,
    relative_path: str,
    tenant_id: int,
    project_id: int,
    repo_name: str,
    source_url_prefix: str = "",
    repo_provider: str = UPLOAD_PROVIDER,
    extra_metadata: dict | None = None,
) -> int:
    """Ingest a single source file and return the number of chunks created."""
    ext = file_path.suffix.lower()
    try:
        content = file_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        logger.warning("source_code_read_failed", file_path=str(file_path))
        return 0

    if not content.strip():
        return 0

    chunks = chunk_source_file(content, relative_path, ext)
    if not chunks:
        return 0
    if extra_metadata:
        for chunk in chunks:
            chunk["metadata"] = {**extra_metadata, **chunk["metadata"]}

    source_url = f"{source_url_prefix}/{relative_path}" if source_url_prefix else ""
    return upsert_chunks(
        tenant_id=tenant_id,
        project_id=project_id,
        source_type="source_code",
        source_name=relative_path,
        source_url=source_url,
        chunks=chunks,
        repo=repo_name,
        repo_provider=repo_provider,
    )


def ingest_source_directory(
    *,
    dir_path: Path,
    tenant_id: int,
    project_id: int,
    repo_name: str,
    source_url_prefix: str = "",
    repo_provider: str = UPLOAD_PROVIDER,
    extra_metadata: dict | None = None,
) -> int:
    """Walk *dir_path*, ingest every supported source file, return total chunk count."""
    total_chunks = 0
    file_count = 0

    for root, dirs, files in os.walk(dir_path):
        dirs[:] = [d for d in dirs if d not in {
            ".git", "node_modules", "__pycache__", ".venv", "venv",
            ".tox", ".mypy_cache", ".pytest_cache", "dist", "build",
        }]

        for fname in files:
            full_path = Path(root) / fname
            ext = full_path.suffix.lower()
            if ext not in SUPPORTED_EXTENSIONS:
                continue

            relative = os.path.relpath(full_path, dir_path)
            count = ingest_source_file(
                file_path=full_path,
                relative_path=relative,
                tenant_id=tenant_id,
                project_id=project_id,
                repo_name=repo_name,
                source_url_prefix=source_url_prefix,
                repo_provider=repo_provider,
                extra_metadata=extra_metadata,
            )
            total_chunks += count
            file_count += 1
            logger.info("source_file_ingested", file=relative, chunks=count)

    logger.info(
        "source_directory_ingestion_complete",
        dir_path=str(dir_path),
        files_processed=file_count,
        total_chunks=total_chunks,
    )
    return total_chunks
