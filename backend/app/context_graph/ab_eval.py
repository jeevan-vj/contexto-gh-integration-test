"""ShopMax vector-only vs vector+graph A/B for the incident context graph."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import Settings
from app.context_graph.models import ProjectSource
from app.context_graph.projection import project_source
from app.context_graph.search import search_incident_context
from app.context_graph.store import InMemoryContextGraphStore, get_context_graph_store

QUERY = "Flash Friday checkout gateway timeout — what fixed SHOP-2201 last time?"
ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUT = ROOT / "docs" / "eval" / "context-graph-ab-last-run.json"


def shopmax_sources() -> list[ProjectSource]:
    return [
        ProjectSource(
            tenant_id=1,
            project_id=10,
            source_name="SHOP-2201-checkout-timeout.md",
            source_type="document",
            chunks=[
                {
                    "id": "c-shop-2201",
                    "payload": {
                        "tenant_id": "1",
                        "project_id": "10",
                        "source_name": "SHOP-2201-checkout-timeout.md",
                        "metadata": {"issue_key": "SHOP-2201"},
                    },
                }
            ],
            extra={"issue_key": "SHOP-2201"},
        ),
        ProjectSource(
            tenant_id=1,
            project_id=10,
            source_name="resolved_incident_2201",
            source_type="resolved_incident",
            chunks=[{"id": "c-res-2201", "payload": {"tenant_id": "1", "project_id": "10"}}],
            extra={
                "incident_resolution_id": 2201,
                "issue_key": "SHOP-2201",
                "mode_summary": {"root_causes": [{"title": "DB pool exhaustion"}]},
                "evidence_chunk_ids": ["c-code-pg"],
                "citations": [
                    {
                        "id": "c-code-pg",
                        "source_type": "source_code",
                        "source_name": "payment_gateway.py",
                        "file_path": "payment_gateway.py",
                    }
                ],
            },
        ),
        ProjectSource(
            tenant_id=1,
            project_id=10,
            source_name="shopmax/checkout#905",
            source_type="github_pr",
            chunks=[
                {
                    "id": "c-pr-905",
                    "payload": {
                        "tenant_id": "1",
                        "project_id": "10",
                        "metadata": {"repo": "shopmax/checkout", "pr_number": 905, "issue_key": "SHOP-2201"},
                    },
                }
            ],
            extra={"repo": "shopmax/checkout", "pr_number": 905, "issue_key": "SHOP-2201"},
        ),
        ProjectSource(
            tenant_id=2,
            project_id=10,
            source_name="SHOP-2201-foreign.md",
            source_type="document",
            chunks=[
                {
                    "id": "c-foreign",
                    "payload": {
                        "tenant_id": "2",
                        "project_id": "10",
                        "metadata": {"issue_key": "SHOP-2201"},
                    },
                }
            ],
            extra={"issue_key": "SHOP-2201"},
        ),
    ]


def run_ab_eval(
    *,
    live_neo4j: bool = False,
    store: Any | None = None,
    out_path: Path | None = DEFAULT_OUT,
) -> dict[str, Any]:
    if live_neo4j:
        if store is None:
            store = get_context_graph_store()
            if store.health().get("backend") != "neo4j":
                raise RuntimeError("live Neo4j is required for --live-neo4j")
            store.clear_contexto_nodes(tenant_id=1)
            store.clear_contexto_nodes(tenant_id=2)
    else:
        store = store or InMemoryContextGraphStore()

    store.initialize_schema()
    for source in shopmax_sources():
        project_source(store, source)

    vector_only = ["c-shop-2201"]
    graph_hits = store.traverse_evidence(
        tenant_id=1,
        project_id=10,
        seed_issue_keys=["SHOP-2201"],
        seed_chunk_ids=["c-shop-2201"],
    )
    graph_ids = list(dict.fromkeys(hit.chunk_id for hit in graph_hits))

    off_chunks, off_metrics = search_incident_context(
        query=QUERY,
        tenant_id=1,
        project_id=10,
        seed_chunk_ids=["c-shop-2201"],
        settings=Settings(rag_context_graph_enabled=False),
    )
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "query": QUERY,
        "neo4j_live": bool(live_neo4j),
        "store": "neo4j" if live_neo4j else "memory",
        "vector_only": {
            "chunk_ids": vector_only,
            "count": len(vector_only),
            "search_metrics": off_metrics,
            "search_chunk_ids": [chunk.get("id") for chunk in off_chunks],
        },
        "vector_plus_graph": {
            "chunk_ids": graph_ids,
            "count": len(graph_ids),
            "includes_prior_resolution": "c-res-2201" in graph_ids,
            "includes_code_evidence": "c-code-pg" in graph_ids,
            "includes_pr": "c-pr-905" in graph_ids,
        },
        "delta": {
            "added_chunk_ids": [item for item in graph_ids if item not in vector_only],
            "recall_gain": len(graph_ids) - len(vector_only),
        },
        "notes": (
            "Live Neo4j projection; identity recall measured on graph chunk IDs."
            if live_neo4j
            else (
                "Live Neo4j was not required. Graph expansion used InMemoryContextGraphStore. "
                "Qdrant resolution of graph hits is skipped in this A/B; identity recall is measured on graph chunk IDs."
            )
        ),
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2) + "\n")
    return payload
