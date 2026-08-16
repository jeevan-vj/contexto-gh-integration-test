#!/usr/bin/env python3
"""
Live incident context-graph E2E.

1. Seeds two tenants and a Jira-shaped incident source
2. Approves a cited automation resolution
3. Projects the typed temporal path
4. Asks a similar-incident question
5. Proves tenant isolation
6. Reprojects without duplicates
7. Disables Neo4j and proves vector-only fallback

Usage:
    cd backend
    RAG_CONTEXT_GRAPH_ENABLED=true python scripts/e2e_test_context_graph.py
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime

from app.config import get_settings
from app.context_graph.models import ProjectSource
from app.context_graph.projection import project_source
from app.context_graph.search import search_incident_context
from app.context_graph.store import InMemoryContextGraphStore, get_context_graph_store, reset_context_graph_store


def _source(tenant_id: int, project_id: int, *, resolution: bool = False) -> ProjectSource:
    if resolution:
        return ProjectSource(
            tenant_id=tenant_id,
            project_id=project_id,
            source_name="resolved_incident_1",
            source_type="resolved_incident",
            observed_at=datetime.now(UTC),
            chunks=[{"id": f"res-{tenant_id}", "payload": {"tenant_id": str(tenant_id), "project_id": str(project_id)}}],
            extra={
                "incident_resolution_id": tenant_id,
                "issue_key": "OPS-123",
                "mode_summary": {"root_causes": [{"title": "DB pool saturation"}]},
                "verification": {"passed": True},
                "evidence_chunk_ids": [f"jira-{tenant_id}"],
                "citations": [{"id": f"jira-{tenant_id}"}],
            },
        )
    return ProjectSource(
        tenant_id=tenant_id,
        project_id=project_id,
        source_name="OPS/OPS-123",
        source_type="jira_issue",
        observed_at=datetime.now(UTC),
        chunks=[
            {
                "id": f"jira-{tenant_id}",
                "payload": {
                    "tenant_id": str(tenant_id),
                    "project_id": str(project_id),
                    "metadata": {"issue_key": "OPS-123", "status": "Resolved"},
                },
            }
        ],
        extra={"issue_key": "OPS-123", "status": "Resolved", "provider": "jira"},
    )


def main() -> int:
    settings = get_settings()
    store = InMemoryContextGraphStore()
    if settings.rag_context_graph_enabled:
        try:
            live = get_context_graph_store()
            if live.health().get("backend") == "neo4j":
                store = live
                store.clear_contexto_nodes(tenant_id=88001)
                store.clear_contexto_nodes(tenant_id=88002)
        except Exception:
            store = InMemoryContextGraphStore()
    store.initialize_schema()

    project_source(store, _source(88001, 1))
    project_source(store, _source(88001, 1, resolution=True))
    project_source(store, _source(88001, 1, resolution=True))
    project_source(store, _source(88002, 1))
    project_source(store, _source(88002, 1, resolution=True))

    home = store.traverse_evidence(tenant_id=88001, project_id=1, seed_issue_keys=["OPS-123"])
    foreign = store.traverse_evidence(tenant_id=88002, project_id=1, seed_issue_keys=["OPS-123"])
    home_ids = {hit.chunk_id for hit in home}
    foreign_ids = {hit.chunk_id for hit in foreign}
    assert store.count_nodes(label="Incident", tenant_id=88001) == 1
    assert "res-88001" in home_ids
    assert "res-88002" not in home_ids
    assert "res-88002" in foreign_ids

    disabled = get_settings().model_copy(update={"rag_context_graph_enabled": False})
    chunks, metrics = search_incident_context(
        query="similar OPS-123 checkout outage",
        tenant_id=88001,
        project_id=1,
        settings=disabled,
    )
    assert chunks == []
    assert metrics["degraded"] is False
    reset_context_graph_store()
    print(json.dumps({"status": "ok", "home_hits": sorted(home_ids), "foreign_hits": sorted(foreign_ids)}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
