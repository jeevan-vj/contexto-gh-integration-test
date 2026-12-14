from datetime import datetime
from pathlib import Path

import fitz
import html2text

from app.ingestion.common import chunk_text, upsert_chunks
from app.ingestion.contextual import infer_markdown_section


def supported_document_suffixes() -> set[str]:
    return {".pdf", ".md", ".markdown", ".txt", ".html", ".htm", ".docx", ".pptx"}


def extract_document_text(file_path: Path) -> str:
    """Extract plain text from a supported document for canonical indexing."""
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        pages = _extract_pdf(file_path)
        return "\n\n".join(f"[Page {page_num}]\n{text}" for page_num, text in pages)
    if suffix in {".md", ".markdown", ".txt"}:
        return _extract_markdown(file_path)
    if suffix in {".html", ".htm"}:
        return _extract_html(file_path)
    if suffix == ".docx":
        return _extract_docx(file_path)
    if suffix == ".pptx":
        return _extract_pptx(file_path)
    raise ValueError(f"Unsupported document format: {suffix}")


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


def _extract_html(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    return html2text.html2text(raw)


def _extract_docx(path: Path) -> str:
    from docx import Document  # noqa: PLC0415

    doc = Document(path)
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    return "\n\n".join(paragraphs)


def _extract_pptx(path: Path) -> str:
    from pptx import Presentation  # noqa: PLC0415

    prs = Presentation(path)
    parts: list[str] = []
    for slide_num, slide in enumerate(prs.slides, start=1):
        texts: list[str] = []
        for shape in slide.shapes:
            if hasattr(shape, "text") and shape.text.strip():
                texts.append(shape.text.strip())
        if texts:
            parts.append(f"Slide {slide_num}\n" + "\n".join(texts))
    return "\n\n".join(parts)


def ingest_document_file(
    *,
    file_path: Path,
    tenant_id: int,
    project_id: int,
    source_url: str,
    source_name: str | None = None,
    source_type: str = "document",
    source_updated_at: datetime | None = None,
) -> int:
    suffix = file_path.suffix.lower()
    name = source_name if source_name is not None else file_path.name
    chunk_items: list[dict] = []

    if suffix == ".pdf":
        for page_num, page_text in _extract_pdf(file_path):
            for chunk in chunk_text(page_text):
                chunk_items.append({"text": chunk, "page": page_num, "metadata": {"page": page_num}})
    elif suffix in {".md", ".markdown", ".txt"}:
        content = _extract_markdown(file_path)
        for chunk in chunk_text(content):
            meta: dict = {}
            if suffix in {".md", ".markdown"}:
                section = infer_markdown_section(content, chunk)
                if section:
                    meta["section_title"] = section
            chunk_items.append({"text": chunk, "metadata": meta})
    elif suffix in {".html", ".htm"}:
        content = _extract_html(file_path)
        for chunk in chunk_text(content):
            chunk_items.append({"text": chunk, "metadata": {}})
    elif suffix == ".docx":
        content = _extract_docx(file_path)
        for chunk in chunk_text(content):
            chunk_items.append({"text": chunk, "metadata": {}})
    elif suffix == ".pptx":
        content = _extract_pptx(file_path)
        for chunk in chunk_text(content):
            chunk_items.append({"text": chunk, "metadata": {}})
    else:
        raise ValueError(f"Unsupported document format: {suffix}")

    return upsert_chunks(
        tenant_id=tenant_id,
        project_id=project_id,
        source_type=source_type,
        source_name=name,
        source_url=source_url,
        chunks=chunk_items,
        source_updated_at=source_updated_at,
    )
