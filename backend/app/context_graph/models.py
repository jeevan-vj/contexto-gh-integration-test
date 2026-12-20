"""Typed DTOs for the incident context-graph projection."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

ISSUE_KEY_RE = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")
GITHUB_REF_RE = re.compile(r"\b([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)\b")
HASH_ISSUE_RE = re.compile(r"(?<![A-Za-z0-9/])#(\d+)\b")

BODY_LINKED_SOURCE_TYPES = frozenset(
    {
        "document",
        "slack_message",
        "email",
        "teams_thread",
        "confluence_page",
    }
)

SUPPORTED_SOURCE_TYPES = frozenset(
    {
        "jira_issue",
        "resolved_incident",
        "github_issue",
        "github_pr",
        *BODY_LINKED_SOURCE_TYPES,
    }
)

_QUERY_STOPWORDS = frozenset(
    {
        "about",
        "after",
        "again",
        "being",
        "could",
        "during",
        "error",
        "errors",
        "fixed",
        "fixes",
        "from",
        "have",
        "having",
        "incident",
        "incidents",
        "issue",
        "issues",
        "last",
        "need",
        "please",
        "same",
        "similar",
        "that",
        "their",
        "there",
        "these",
        "this",
        "those",
        "time",
        "what",
        "when",
        "where",
        "which",
        "with",
        "would",
        "your",
    }
)

_MAX_LINKED_ISSUE_KEYS = 5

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
        "PullRequest",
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


def extract_github_refs(text: str, *, repo: str | None = None) -> list[str]:
    if not text and not repo:
        return []
    seen: list[str] = []
    for match in GITHUB_REF_RE.finditer(text or ""):
        key = f"{match.group(1)}#{match.group(2)}"
        if key not in seen:
            seen.append(key)
    if repo:
        for match in HASH_ISSUE_RE.finditer(text or ""):
            key = f"{repo}#{match.group(1)}"
            if key not in seen:
                seen.append(key)
    return seen


def query_match_tokens(text: str, *, limit: int = 8) -> list[str]:
    """Distinctive lowercase tokens used to seed incidents when no issue key is present."""
    if not text:
        return []
    seen: list[str] = []
    for token in re.findall(r"[a-z0-9][a-z0-9_-]{4,}", text.lower()):
        if token in _QUERY_STOPWORDS or token.isdigit() or token in seen:
            continue
        seen.append(token)
        if len(seen) >= limit:
            break
    return seen


def chunk_search_blobs(chunks: list[dict[str, Any]] | None) -> list[str]:
    blobs: list[str] = []
    for chunk in chunks or []:
        payload = chunk.get("payload") or {}
        meta = payload.get("metadata") or chunk.get("metadata") or {}
        parts = [
            chunk.get("text"),
            chunk.get("chunk_text"),
            chunk.get("content"),
            chunk.get("source_name"),
            payload.get("chunk_text"),
            payload.get("text"),
            payload.get("content"),
            payload.get("source_name"),
            payload.get("issue_key"),
            meta.get("issue_key"),
            meta.get("source_name"),
        ]
        blobs.append(" ".join(str(part) for part in parts if part))
    return blobs


def linked_issue_keys(
    source_name: str,
    chunks: list[dict[str, Any]] | None = None,
    extra: dict[str, Any] | None = None,
) -> list[str]:
    """Issue keys and GitHub refs named by a source name, metadata, or body."""
    seen: list[str] = []

    def add(key: Any) -> None:
        text = str(key or "").strip()
        if text and text not in seen:
            seen.append(text)

    extra = extra or {}
    add(extra.get("issue_key"))
    blobs = [source_name, *chunk_search_blobs(chunks)]
    for blob in blobs:
        for key in extract_issue_keys(blob):
            add(key)
        for key in extract_github_refs(blob):
            add(key)
    for chunk in chunks or []:
        payload = chunk.get("payload") or {}
        meta = payload.get("metadata") or chunk.get("metadata") or {}
        add(meta.get("issue_key") or payload.get("issue_key") or chunk.get("issue_key"))
        repo = meta.get("repo") or payload.get("repo") or extra.get("repo")
        number = (
            meta.get("issue_number")
            or meta.get("pr_number")
            or payload.get("issue_number")
            or payload.get("pr_number")
            or extra.get("issue_number")
            or extra.get("pr_number")
        )
        if repo and number:
            add(f"{repo}#{number}")
    return seen[:_MAX_LINKED_ISSUE_KEYS]


def seed_issue_keys_from_chunks(chunks: list[dict[str, Any]] | None) -> list[str]:
    seen: list[str] = []
    for chunk in chunks or []:
        payload = chunk.get("payload") or chunk
        meta = payload.get("metadata") or {}
        source_name = str(payload.get("source_name") or meta.get("source_name") or "")
        for key in (
            *extract_issue_keys(source_name),
            *extract_github_refs(source_name),
        ):
            if key not in seen:
                seen.append(key)
        issue_key = meta.get("issue_key") or payload.get("issue_key")
        if issue_key and str(issue_key) not in seen:
            seen.append(str(issue_key))
        repo = meta.get("repo") or payload.get("repo")
        number = meta.get("issue_number") or meta.get("pr_number") or payload.get("issue_number") or payload.get("pr_number")
        if repo and number:
            key = f"{repo}#{number}"
            if key not in seen:
                seen.append(key)
    return seen


def should_project_source(
    source_type: str,
    source_name: str,
    chunks: list[dict[str, Any]] | None = None,
) -> bool:
    if source_type in {"jira_issue", "resolved_incident", "github_issue", "github_pr"}:
        return True
    if source_type not in BODY_LINKED_SOURCE_TYPES:
        return False
    return bool(linked_issue_keys(source_name, chunks))


def project_node_id(tenant_id: int, project_id: int) -> str:
    return f"project:{tenant_id}:{project_id}"


def incident_node_id(tenant_id: int, project_id: int, issue_key: str) -> str:
    return f"incident:{tenant_id}:{project_id}:{issue_key}"


def pull_request_node_id(tenant_id: int, project_id: int, repo: str, number: int | str) -> str:
    return f"pr:{tenant_id}:{project_id}:{repo}#{number}"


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
    root_causes: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    verification: str | None = None


@dataclass
class ProjectSource:
    tenant_id: int
    project_id: int
    source_name: str
    source_type: str
    chunks: list[dict[str, Any]]
    observed_at: datetime | None = None
    extra: dict[str, Any] = field(default_factory=dict)
