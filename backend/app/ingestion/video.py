import math
from pathlib import Path

from openai import OpenAI

from app.config import get_settings
from app.ingestion.common import upsert_chunks


def _group_segments(segments: list[dict], size: int = 3) -> list[dict]:
    grouped: list[dict] = []
    for i in range(0, len(segments), size):
        block = segments[i : i + size]
        text = " ".join(s.get("text", "").strip() for s in block).strip()
        if not text:
            continue
        grouped.append(
            {
                "text": text,
                "video_start_time": float(block[0].get("start", 0.0)),
                "video_end_time": float(block[-1].get("end", block[0].get("start", 0.0))),
                "metadata": {
                    "segment_count": len(block),
                    "duration": math.ceil(float(block[-1].get("end", 0.0)) - float(block[0].get("start", 0.0))),
                },
            }
        )
    return grouped


def ingest_video_file(*, file_path: Path, tenant_id: int, project_id: int, source_url: str) -> int:
    settings = get_settings()
    client = OpenAI(api_key=settings.openai_api_key)

    with file_path.open("rb") as video_file:
        transcript = client.audio.transcriptions.create(
            model=settings.openai_whisper_model,
            file=video_file,
            response_format="verbose_json",
            timestamp_granularities=["segment"],
        )

    segments = []
    for segment in getattr(transcript, "segments", []) or []:
        segments.append(
            {
                "text": segment.get("text", "") if isinstance(segment, dict) else segment.text,
                "start": segment.get("start", 0.0) if isinstance(segment, dict) else segment.start,
                "end": segment.get("end", 0.0) if isinstance(segment, dict) else segment.end,
            }
        )

    if not segments:
        raise ValueError("No transcript segments found")

    chunk_items = _group_segments(segments)

    return upsert_chunks(
        tenant_id=tenant_id,
        project_id=project_id,
        source_type="video",
        source_name=file_path.name,
        source_url=source_url,
        chunks=chunk_items,
    )
