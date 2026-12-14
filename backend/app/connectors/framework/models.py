"""Value types exchanged between connectors, the runner, and the index stage (ADR-0005)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ConnectorCheckpoint(BaseModel):
    """Resumable position inside one attempt. Subclasses add provider fields; values must be JSON-safe."""

    has_more: bool = True


class ConnectorDocument(BaseModel):
    source_name: str
    source_type: str
    text: str
    source_url: str = ""
    updated_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    # False for sources without a delta ledger (Slack messages, code files).
    ledger: bool = True
    seen_at: datetime | None = None


class SlimDocument(BaseModel):
    source_name: str
    source_type: str


class ConnectorFailure(BaseModel):
    """A document (``source_name``) or entity (``entity_id``, e.g. ``project:BETA``) that failed."""

    message: str
    source_name: str | None = None
    entity_id: str | None = None


@dataclass(frozen=True)
class CheckpointDone:
    checkpoint: ConnectorCheckpoint


@dataclass
class DocumentBatch:
    documents: list[ConnectorDocument] = field(default_factory=list)
