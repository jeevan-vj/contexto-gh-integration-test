import base64
import re
from pathlib import Path

from app.logging import get_logger

logger = get_logger(__name__)

TEXT_EXTENSIONS = {
    ".txt", ".md", ".csv", ".json", ".xml", ".yaml", ".yml", ".toml",
    ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go", ".rs",
    ".html", ".css", ".sql", ".sh", ".rb", ".cpp", ".c", ".h",
    ".log",
}

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}

MAX_TEXT_CHARS = 4000


def _resolve_attachment_path(url: str, storage_dir: str) -> Path | None:
    """Convert an attachment URL back to a local file path."""
    match = re.match(r"/api/chat/attachments/(\d+)/([a-f0-9]+)/(.+)", url)
    if not match:
        return None
    tenant_id, attachment_id, filename = match.groups()
    safe_filename = f"{attachment_id}_{filename}"
    path = Path(storage_dir).resolve() / tenant_id / "chat-attachments" / safe_filename
    return path if path.exists() else None


def _read_text_file(path: Path) -> str:
    """Read a text file, truncate to MAX_TEXT_CHARS."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        if len(text) > MAX_TEXT_CHARS:
            text = text[:MAX_TEXT_CHARS] + f"\n\n... [truncated, {len(text)} total chars]"
        return text
    except Exception as e:
        logger.warning("attachment_text_read_failed", path=str(path), error=str(e))
        return f"[Could not read file: {e}]"


def _read_pdf(path: Path) -> str:
    """Extract text from a PDF file."""
    try:
        import fitz  # noqa: PLC0415
        doc = fitz.open(path)
        pages = []
        for page in doc:
            pages.append(page.get_text())
        text = "\n\n".join(pages)
        doc.close()
        if len(text) > MAX_TEXT_CHARS:
            text = text[:MAX_TEXT_CHARS] + f"\n\n... [truncated, {len(text)} total chars]"
        return text
    except Exception as e:
        logger.warning("attachment_pdf_read_failed", path=str(path), error=str(e))
        return f"[Could not extract PDF text: {e}]"


def _read_xlsx(path: Path) -> str:
    """Read an xlsx file as a text preview."""
    try:
        import openpyxl  # noqa: PLC0415
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        lines = []
        for sheet_name in wb.sheetnames[:3]:
            sheet = wb[sheet_name]
            lines.append(f"--- Sheet: {sheet_name} ---")
            row_count = 0
            for row in sheet.iter_rows(values_only=True):
                line = "\t".join(str(cell) if cell is not None else "" for cell in row)
                lines.append(line)
                row_count += 1
                if row_count >= 50:
                    lines.append("... [more rows truncated]")
                    break
        wb.close()
        text = "\n".join(lines)
        if len(text) > MAX_TEXT_CHARS:
            text = text[:MAX_TEXT_CHARS] + "\n... [truncated]"
        return text
    except Exception as e:
        logger.warning("attachment_xlsx_read_failed", path=str(path), error=str(e))
        return f"[Could not read spreadsheet: {e}]"


def _encode_image(path: Path) -> str:
    """Base64-encode an image for vision API."""
    data = path.read_bytes()
    return base64.b64encode(data).decode("utf-8")


def process_attachments(
    attachments: list[dict],
    storage_dir: str,
) -> list[dict]:
    """
    Process chat attachments into structured context for the agent.

    Returns a list of dicts with keys:
        filename, content_type, text_content, is_image, base64_data
    """
    results = []
    for att in attachments:
        url = att.get("url", "")
        filename = att.get("filename", "unknown")
        content_type = att.get("content_type", "")
        ext = Path(filename).suffix.lower()

        file_path = _resolve_attachment_path(url, storage_dir)
        if not file_path:
            logger.warning("attachment_not_found", url=url)
            results.append({
                "filename": filename,
                "content_type": content_type,
                "text_content": "[File not found on server]",
                "is_image": False,
                "base64_data": None,
            })
            continue

        if ext in IMAGE_EXTENSIONS:
            results.append({
                "filename": filename,
                "content_type": content_type,
                "text_content": None,
                "is_image": True,
                "base64_data": _encode_image(file_path),
            })
        elif ext == ".pdf":
            results.append({
                "filename": filename,
                "content_type": content_type,
                "text_content": _read_pdf(file_path),
                "is_image": False,
                "base64_data": None,
            })
        elif ext == ".xlsx":
            results.append({
                "filename": filename,
                "content_type": content_type,
                "text_content": _read_xlsx(file_path),
                "is_image": False,
                "base64_data": None,
            })
        elif ext in TEXT_EXTENSIONS:
            results.append({
                "filename": filename,
                "content_type": content_type,
                "text_content": _read_text_file(file_path),
                "is_image": False,
                "base64_data": None,
            })
        else:
            results.append({
                "filename": filename,
                "content_type": content_type,
                "text_content": f"[Unsupported file type: {ext}]",
                "is_image": False,
                "base64_data": None,
            })

        logger.info("attachment_processed", filename=filename, ext=ext, is_image=ext in IMAGE_EXTENSIONS)

    return results
