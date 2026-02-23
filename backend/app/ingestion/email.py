from email import policy
from email.parser import BytesParser
from pathlib import Path

from app.ingestion.common import chunk_text, upsert_chunks


def ingest_email_file(*, file_path: Path, tenant_id: int, project_id: int, source_url: str) -> int:
    with file_path.open("rb") as fp:
        msg = BytesParser(policy=policy.default).parse(fp)

    body = msg.get_body(preferencelist=("plain", "html"))
    content = body.get_content() if body else ""

    chunks = [
        {
            "text": chunk,
            "metadata": {"email_from": msg.get("From", ""), "email_subject": msg.get("Subject", "")},
        }
        for chunk in chunk_text(content)
    ]

    return upsert_chunks(
        tenant_id=tenant_id,
        project_id=project_id,
        source_type="email",
        source_name=file_path.name,
        source_url=source_url,
        chunks=chunks,
    )
