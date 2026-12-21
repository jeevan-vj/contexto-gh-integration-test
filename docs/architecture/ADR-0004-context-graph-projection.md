# ADR-0004: Neo4j incident context-graph projection

Status

Accepted

Date

2026-08-16

## Context

Vector search answers “what is similar?” It does not reliably answer “what is connected, current, approved, and previously successful?” for repeated customer/project incidents. Contexto previously had a Postgres LLM knowledge graph (`RAG_KG_ENABLED`) that extracted generic entities from chunks. That path was optional, slow with local models, and was not a temporal incident memory. Phase 0 removed it on 2026-12-21 ([ADR-0009](ADR-0009-project-acl-audit-and-kg-retirement.md)). This projection is unchanged.

The product spine remains: ingest/sync → remember → retrieve similar evidence → synthesize cited guidance. A context graph must improve recall of prior resolutions without becoming a second system of record or a citation source.

## Decision

1. **PostgreSQL remains canonical** for users, tenants, connectors, and approved `IncidentResolution` rows.
2. **Qdrant remains the evidence index.** Synthesis may cite only retrieved Qdrant chunk IDs.
3. **Neo4j Community is a rebuildable projection**, not a source of truth. Facts newer than restored Postgres/Qdrant must be discarded by rebuild.
4. **Keep the existing LLM KG separate.** Introduce `RAG_CONTEXT_GRAPH_ENABLED`. Do not migrate `kg_*` tables or make LLM-extracted facts canonical.
5. **Ontology is incident-only:** deterministic `jira_issue`, `github_issue`, `github_pr`, issue-keyed documents, and human-approved `resolved_incident` records. Code evidence is attached from citations, not LLM-extracted.
6. **Every Cypher query is parameterized and tenant/project constrained**, with optional `as_of` predicates. No model-generated Cypher.
7. **Fail soft.** Graph unavailability leaves vector retrieval operational and is visible on local health when the flag is enabled.

## Alternatives Considered

1. Expand the Postgres LLM KG into a context graph — rejected; it is extractive, not temporal, and not typed to incidents.
2. Graphiti/Zep as the ingest engine — deferred; useful later for conversational memory, not this slice.
3. Kuzu / FalkorDB / Memgraph / Apache AGE — rejected for archive, license, or ecosystem fit on a local open-source stack.
4. Community-summary / global GraphRAG — out of scope; does not improve cited incident recall.

## Trade-offs

Advantages

- Typed temporal paths from a Jira issue to an approved resolution and its evidence chunks.
- Rebuildable after restore; cannot silently retain newer graph facts.
- Existing RAG stack (RRF, rerank, citation mapping) stays authoritative.

Disadvantages

- Another datastore to operate locally (Compose volume + health + rebuild).
- Follow-on slices add GitHub/docs/code evidence, chat approval, SSE metrics, and temporal close-on-delete. The graph is still not a system of record.

## Consequences

- Local production Compose must pin Neo4j Community, bind Bolt to `127.0.0.1`, and persist `contexto_neo4j_data`.
- Restore must rebuild the graph from Qdrant incident sources and Postgres `IncidentResolution` rows.
- Staging / isolated checkout may enable the context graph against Bolt `:7688`. The code default and `deploy-prod.sh` first-create template stay `RAG_CONTEXT_GRAPH_ENABLED=false`. Daily instance enable is an operator env flip on `~/.contexto/prod/.env` after live A/B eval, not a new-install default.
- Citation mapping in synthesis remains the only citation authority.
- Chat PATCH resolve no longer auto-indexes; memory requires draft + approve (`MEM-1`/`MEM-2`).
- `delete_chunks_by_source` closes graph facts fail-soft (`CG-5`).

## Related

- Spec: [`docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`](../INCIDENT_CONTEXT_GRAPH_SPEC.md)
- Roadmap: `CG-1` in [`docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`](../RAG_AND_JAN_IMPROVEMENT_ROADMAP.md)
- Existing LLM KG: `backend/app/kg/`
