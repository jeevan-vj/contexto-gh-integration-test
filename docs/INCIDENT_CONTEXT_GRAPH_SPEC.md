# Incident Context Graph — CG-1 spec

Date: 2026-08-16 (ops update 2026-08-26)  
Roadmap: `CG-1`  
ADR: [`ADR-0004`](./architecture/ADR-0004-context-graph-projection.md)

## Problem / user story

When a production issue hits a customer/project, an engineer asks Contexto about a similar Jira incident and should immediately get the prior **approved** resolution plus the original cited evidence — not just textually similar chunks.

## Acceptance criteria

- Neo4j Community is pinned in Compose; production Bolt binds `127.0.0.1:7687`; data lives on external volume `contexto_neo4j_data`; browser UI is development-only.
- `RAG_CONTEXT_GRAPH_ENABLED` defaults false and is fail-soft. `RAG_KG_ENABLED` is unchanged.
- Projecting the same `jira_issue` or approved `resolved_incident` twice creates no duplicate identity nodes.
- A status change closes the previous temporal fact (`valid_to`) instead of deleting history.
- Graph queries always filter `tenant_id` and project scope; foreign-tenant and out-of-project chunks are rejected.
- A vector seed (issue key or chunk id) can expand through allow-listed edges to a prior `resolved_incident` chunk.
- Synthesis citations still map only to retrieved Qdrant chunk IDs.
- Graph-unavailable retrieval degrades to vector-only.
- Approval of an automation run is idempotent per `automation_run_id`, retains evidence chunk IDs / citations / verification, and enqueues one projection.
- Restore rebuilds only Contexto-managed labels from Qdrant incident sources + Postgres approvals.
- Chat Resolve & Save drafts a structured resolution, then approve writes `IncidentResolution` + `resolved_incident` (no auto `resolved_chat` index).
- GitHub issues/PRs and issue-keyed documents project as incidents; `source_code` citations attach as evidence.
- Source delete closes temporal facts (`valid_to`) instead of `DETACH DELETE`.
- SSE `done` and `agent_trace_json` expose `context_graph_*` metrics; the UI badge is not a citation.
- `GET /health` and `GET /health/live` stay process liveness. `GET /health/ready` is structured (Postgres, Qdrant, Redis, production config, optional chat LLM). When the graph flag is on, Neo4j must also be reachable or ready returns 503. Chat remains fail-soft.
- Rebuild hydrates `source_code` evidence from Qdrant point IDs on resolution/PR citations. `source_code` is not a first-class incident source type.
- Restore rebuild is fail-closed when `RAG_CONTEXT_GRAPH_ENABLED=true`.
- Live A/B: `python backend/scripts/ab_eval_context_graph.py --live-neo4j` writes [`docs/eval/context-graph-ab-last-run.json`](./eval/context-graph-ab-last-run.json) with `neo4j_live: true`.

## Contract

### Configuration

| Env | Default | Notes |
| --- | --- | --- |
| `RAG_CONTEXT_GRAPH_ENABLED` | `false` | Independent of `RAG_KG_ENABLED` |
| `NEO4J_URI` | `bolt://localhost:7687` | |
| `NEO4J_USERNAME` | `neo4j` | |
| `NEO4J_PASSWORD` | `contexto` | Override in production env file |
| `NEO4J_DATABASE` | `neo4j` | App-only. Do not pass this into the Neo4j container; the image maps `NEO4J_*` onto `neo4j.conf`. |
| `CONTEXT_GRAPH_QUERY_TIMEOUT_SECONDS` | `5` | |
| `CONTEXT_GRAPH_MAX_HOPS` | `3` | Bounded typed traversal |
| `CONTEXT_GRAPH_STORE` | `neo4j` | `memory` for unit tests |

### Ontology (v1)

Nodes: `Project`, `Incident`, `IncidentResolution`, `RootCause`, `ResolutionAction`, `Verification`, `EvidenceChunk`, `AutomationRun`, `Fact`, `PullRequest`  
Edges: `BELONGS_TO`, `RESOLVED_BY`, `HAS_ROOT_CAUSE`, `HAS_ACTION`, `VERIFIED_BY`, `SUPPORTED_BY`, `DERIVED_FROM`, `HAS_FACT`

Every node/edge carries `tenant_id`, `project_id`, stable source identity, `observed_at`, `valid_from`, `valid_to`, transaction timestamps, `authority`, and provenance chunk ID where applicable.

### Retrieval

`search_incident_context(query, tenant_id, project_id, seed_chunk_ids, as_of)`:

1. Extract Jira-style keys (`[A-Z][A-Z0-9]+-\d+`), GitHub refs (`owner/repo#123` / `#123` with seed repo), plus vector-result chunk IDs as seeds.
2. Traverse only the allow-listed edge types at `CONTEXT_GRAPH_MAX_HOPS`.
3. Resolve hits to Qdrant point IDs and defense-in-depth filter tenant/project.
4. Rank current / approved / short paths first; merge via existing RRF.

Request state: `context_graph_used`, `context_graph_result_count`, `context_graph_latency_ms`, `context_graph_degraded`.

## Edge cases

- Disabled flag: no driver, no enqueue, `/health/ready` skips Neo4j, local health is informational.
- Enabled but unreachable: `/health/ready` fails; chat still returns vector results.
- Re-approve same automation run: one `IncidentResolution` row, same `source_name`, no duplicate graph identities.
- Cross-tenant seed: rejected even if Neo4j returned it.
- `as_of` before a later status/resolution: closed facts are excluded.

## Out of scope

Graphiti/Zep, global GraphRAG, LLM-generated Cypher, graph UI, full connector ontology, MCP graph tools, conversational memory, Neo4j HA, replacing Postgres/Qdrant/LangGraph.
