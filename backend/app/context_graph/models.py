"""Typed DTOs for the incident context-graph projection."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

ISSUE_KEY_RE = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")

SUPPORTED_SOURCE_TYPES = frozenset({"jira_issue", "resolved_incident"})

ALLOWED_REL_TYPES = frozenset(
    {
        "BELONGS_TO",
        "RESOLVED_BY",
        "HAS_ROOT_CAUSE",
        "HAS_ACTION",
        "VERIFIED_BY",
        "SUPPORTED_BY",
        "DERIVED_FROM",
        "HAS_FACT",
    }
)

CONTEXTO_LABELS = frozenset(
    {
        "ContextNode",
        "Project",
        "Incident",
        "IncidentResolution",
        "RootCause",
        "ResolutionAction",
        "Verification",
        "EvidenceChunk",
        "AutomationRun",
        "Fact",
    }
)

AUTHORITY_CONNECTOR = "connector"
AUTHORITY_APPROVED = "human_approved"


def extract_issue_keys(text: str) -> list[str]:
    if not text:
        return []
    seen: list[str] = []
    for match in ISSUE_KEY_RE.finditer(text):
        key = match.group(1)
        if key not in seen:
            seen.append(key)
    return seen


def project_node_id(tenant_id: int, project_id: int) -> str:
    return f"project:{tenant_id}:{project_id}"


def incident_node_id(tenant_id: int, project_id: int, issue_key: str) -> str:
    return f"incident:{tenant_id}:{project_id}:{issue_key}"


def resolution_node_id(tenant_id: int, resolution_id: int) -> str:
    return f"resolution:{tenant_id}:{resolution_id}"


def root_cause_node_id(tenant_id: int, resolution_id: int, index: int) -> str:
    return f"root_cause:{tenant_id}:{resolution_id}:{index}"


def action_node_id(tenant_id: int, resolution_id: int, index: int) -> str:
    return f"action:{tenant_id}:{resolution_id}:{index}"


def verification_node_id(tenant_id: int, resolution_id: int) -> str:
    return f"verification:{tenant_id}:{resolution_id}"


def evidence_chunk_node_id(chunk_id: str) -> str:
    return f"chunk:{chunk_id}"


def automation_run_node_id(tenant_id: int, run_id: int) -> str:
    return f"automation_run:{tenant_id}:{run_id}"


def status_fact_node_id(tenant_id: int, project_id: int, issue_key: str, status: str) -> str:
    return f"fact:{tenant_id}:{project_id}:{issue_key}:status:{status}"


@dataclass
class GraphNode:
    node_id: str
    labels: tuple[str, ...]
    properties: dict[str, Any]


@dataclass
class GraphEdge:
    source_id: str
    target_id: str
    rel_type: str
    properties: dict[str, Any]


@dataclass
class GraphHit:
    chunk_id: str
    hops: int
    authority: str = AUTHORITY_CONNECTOR
    current: bool = True
    path_rel_types: tuple[str, ...] = ()


@dataclass
class ProjectSource:
    tenant_id: int
    project_id: int
    source_name: str
    source_type: str
    chunks: list[dict[str, Any]]
    observed_at: datetime | None = None
    extra: dict[str, Any] = field(default_factory=dict)
