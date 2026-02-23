from pathlib import Path

import fitz

from app.ingestion.common import chunk_text, upsert_chunks


def _extract_pdf(path: Path) -> list[tuple[int, str]]:
    doc = fitz.open(path)
    output: list[tuple[int, str]] = []
    for idx, page in enumerate(doc):
        text = page.get_text("text").strip()
        if text:
            output.append((idx + 1, text))
    return output


def _extract_markdown(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def ingest_document_file(*, file_path: Path, tenant_id: int, project_id: int, source_url: str) -> int:
    suffix = file_path.suffix.lower()
    chunk_items: list[dict] = []

    if suffix == ".pdf":
        for page_num, page_text in _extract_pdf(file_path):
            for chunk in chunk_text(page_text):
                chunk_items.append({"text": chunk, "page": page_num, "metadata": {"page": page_num}})
    elif suffix in {".md", ".markdown", ".txt"}:
        content = _extract_markdown(file_path)
        for chunk in chunk_text(content):
            chunk_items.append({"text": chunk, "metadata": {}})
    else:
        raise ValueError("Unsupported document format")

    return upsert_chunks(
        tenant_id=tenant_id,
        project_id=project_id,
        source_type="document",
        source_name=file_path.name,
        source_url=source_url,
        chunks=chunk_items,
    )
