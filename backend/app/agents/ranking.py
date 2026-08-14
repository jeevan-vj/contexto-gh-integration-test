"""Post-retrieval ranking controls: recency decay and source diversity caps (R7/R8)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from app.logging import get_logger


logger = get_logger(__name__)

# Half-life in days; 0 means no decay for that source_type.
DEFAULT_RECENCY_HALF_LIVES_DAYS: dict[str, float] = {
    "slack_message": 30.0,
    "teams_thread": 30.0,
    "resolved_chat": 30.0,
    "resolved_incident": 30.0,
    "github_issue": 90.0,
    "github_pr": 90.0,
    "github_commit": 30.0,
    "jira_issue": 90.0,
    "document": 0.0,
    "email": 0.0,
    "video": 0.0,
    "source_code": 0.0,
    "github_wiki": 0.0,
    "github_discussion": 0.0,
    "sharepoint_document": 0.0,
    "sharepoint_page": 0.0,
    "onenote_page": 0.0,
    "confluence_page": 0.0,
}


def parse_half_lives_json(raw: str | None) -> dict[str, float]:
    """Merge JSON overrides onto defaults. Invalid JSON → defaults only."""
    merged = dict(DEFAULT_RECENCY_HALF_LIVES_DAYS)
    if not raw or not str(raw).strip():
        return merged
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("rag_recency_half_lives_json_invalid")
        return merged
    if not isinstance(data, dict):
        logger.warning("rag_recency_half_lives_json_not_object")
        return merged
    for key, value in data.items():
        try:
            merged[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    return merged


def _payload(chunk: dict[str, Any]) -> dict[str, Any]:
    payload = chunk.get("payload")
    return payload if isinstance(payload, dict) else {}


def _source_name(chunk: dict[str, Any]) -> str:
    name = str(_payload(chunk).get("source_name") or "").strip()
    if name:
        return name
    return str(chunk.get("id") or "")


def _source_type(chunk: dict[str, Any]) -> str:
    return str(_payload(chunk).get("source_type") or "").strip()


def _rank_key(chunk: dict[str, Any]) -> float:
    if "rerank_score" in chunk and chunk["rerank_score"] is not None:
        return float(chunk["rerank_score"])
    return float(chunk.get("score") or 0.0)


def _chunk_timestamp(chunk: dict[str, Any]) -> int | None:
    payload = _payload(chunk)
    for key in ("source_updated_at", "created_at"):
        raw = payload.get(key)
        if raw is None:
            continue
        try:
            return int(raw)
        except (TypeError, ValueError):
            continue
    return None


def _half_life_for(source_type: str, half_lives: dict[str, float]) -> float:
    if source_type in half_lives:
        return float(half_lives[source_type])
    # Prefix families (sharepoint_*, onenote_*, confluence_*) default off unless overridden.
    for prefix in ("sharepoint_", "onenote_", "confluence_"):
        if source_type.startswith(prefix):
            return float(half_lives.get(source_type, 0.0))
    return float(half_lives.get(source_type, 0.0))


def apply_recency_decay(
    chunks: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    half_lives: dict[str, float] | None = None,
    enabled: bool = False,
) -> list[dict[str, Any]]:
    """Multiply scores by 0.5 ** (age_days / half_life_days); re-sort descending."""
    if not enabled or not chunks:
        return chunks

    now_utc = now or datetime.now(UTC)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=UTC)
    lives = half_lives if half_lives is not None else DEFAULT_RECENCY_HALF_LIVES_DAYS
    now_ts = now_utc.timestamp()

    decayed: list[dict[str, Any]] = []
    for chunk in chunks:
        base = float(chunk.get("score") or 0.0)
        source_type = _source_type(chunk)
        half_life = _half_life_for(source_type, lives)
        ts = _chunk_timestamp(chunk)

        factor = 1.0
        age_days = 0.0
        if half_life > 0 and ts is not None:
            age_days = max(0.0, (now_ts - float(ts)) / 86400.0)
            factor = 0.5 ** (age_days / half_life)

        updated = {
            **chunk,
            "score": base * factor,
            "recency_factor": factor,
            "recency_age_days": age_days,
        }
        decayed.append(updated)

    return sorted(decayed, key=lambda c: float(c.get("score") or 0.0), reverse=True)


def apply_diversity_caps(
    chunks: list[dict[str, Any]],
    *,
    max_per_name: int = 2,
    max_per_type: int = 4,
    enabled: bool = False,
) -> list[dict[str, Any]]:
    """Keep highest-ranked chunks under per-source_name and per-source_type caps."""
    if not enabled or not chunks:
        return chunks

    name_limit = max(1, int(max_per_name))
    type_limit = max(1, int(max_per_type))
    ordered = sorted(chunks, key=_rank_key, reverse=True)

    name_counts: dict[str, int] = {}
    type_counts: dict[str, int] = {}
    kept: list[dict[str, Any]] = []

    for chunk in ordered:
        name = _source_name(chunk)
        source_type = _source_type(chunk) or "_unknown"
        if name_counts.get(name, 0) >= name_limit:
            continue
        if type_counts.get(source_type, 0) >= type_limit:
            continue
        name_counts[name] = name_counts.get(name, 0) + 1
        type_counts[source_type] = type_counts.get(source_type, 0) + 1
        kept.append(chunk)

    return kept
