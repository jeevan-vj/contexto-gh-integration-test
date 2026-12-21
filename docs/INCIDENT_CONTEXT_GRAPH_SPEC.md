# Incident Context Graph — CG-1 spec

Date: 2026-08-16 (ops update 2026-08-26, recall update 2026-10-02)  
Roadmap: `CG-1`  
ADR: [`ADR-0004`](./architecture/ADR-0004-context-graph-projection.md)

## Problem / user story

When a production issue hits a customer/project, an engineer asks Contexto about a similar Jira incident and should immediately get the prior **approved** resolution plus the original cited evidence — not just textually similar chunks.

## Acceptance criteria

- Neo4j Community is pinned in Compose; production Bolt binds `127.0.0.1:7687`; data lives on external volume `contexto_neo4j_data`; browser UI is development-only.
- `RAG_CONTEXT_GRAPH_ENABLED` defaults false and is fail-soft. The Postgres `RAG_KG_ENABLED` path was removed in ADR-0009.
- Projecting the same `jira_issue` or approved `resolved_incident` twice creates no duplicate identity nodes.
- A status change closes the previous temporal fact (`valid_to`) instead of deleting history.
- Graph queries always filter `tenant_id` and project scope; foreign-tenant and out-of-project chunks are rejected.
- A vector seed (issue key or chunk id) can expand through allow-listed edges to a prior `resolved_incident` chunk.
- Synthesis citations still map only to retrieved Qdrant chunk IDs.
- Graph-unavailable retrieval degrades to vector-only.
- Approval of an automation run is idempotent per `automation_run_id`, retains evidence chunk IDs / citations / verification, and enqueues one projection.
- Restore rebuilds only Contexto-managed labels from Qdrant incident sources + Postgres approvals.
- Chat Resolve & Save drafts a structured resolution, then approve writes `IncidentResolution` + `resolved_incident` (no auto `resolved_chat` index).
- Citation chunk identity (EKR-006, 2026-12-14): each synthesis citation carries `id`, the Qdrant point ID it was built from. The assistant `agent_trace_json` stores `cited_chunk_ids` (citation order) and `retrieved_chunk_ids`. The session draft fills `evidence_chunk_ids` with cited IDs only. Approval returns 422 for any `evidence_chunk_ids` entry the session never retrieved or cited. Approval also replaces each client citation with the persisted citation of the same `id`, and rejects citations that match neither. `POST /api/chat` returns 422 when a scoped session's tenant differs from the request tenant, or when both project IDs are set and differ; the chat UI clears the open session when the workspace selector no longer matches it (`frontend/src/lib/session-scope.ts`). Draft and approval ignore persisted citations stamped with another tenant. Approval deduplicates evidence IDs and citations. Automation-run evidence is unchanged.
- GitHub issues/PRs and issue-keyed documents project as incidents; `source_code` citations attach as evidence.
- Slack, email, Teams, Confluence, and documents also project when the body names an issue key (at most five keys). A later mention keeps an existing ticket's `source_name`, `source_type`, and `status`, and appends the mention onto `search_text`. `source_code` stays out of `SUPPORTED_SOURCE_TYPES`.
- A question with no issue key can seed up to three current incidents by distinctive token overlap on `search_text`. An explicit issue key does not fuzzy-add other incidents.
- Neo4j retrieval uses two directed patterns. A hop cap of 1 returns the incident's own evidence. A cap of 2 or more also returns the approved resolution and its root-cause, action, and verification strings. Closed relationships stay out. `BELONGS_TO` is stored and is not a traversal edge.
- Synthesis evidence may include `prior_resolution`, `graph_hops`, `graph_path`, and, on an approved path, `root_causes`, `actions`, and `verification`. Citations stay Qdrant fields only.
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
| `RAG_CONTEXT_GRAPH_ENABLED` | `false` | The Postgres KG flag was removed (ADR-0009) |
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
2. When the question itself has no issue key, add up to three issue keys whose `search_text` contains at least two distinctive tokens from the question (stopwords dropped, token length at least 5).
3. From each seed incident, follow `SUPPORTED_BY` to that incident's evidence. When `CONTEXT_GRAPH_MAX_HOPS` is at least 2, also follow `RESOLVED_BY` then `SUPPORTED_BY` to the approved evidence. A vector chunk id walks back along `SUPPORTED_BY` to the incident (through the resolution or pull request that owns the chunk when needed) and then uses those same patterns. `BELONGS_TO`, `HAS_FACT`, `HAS_ROOT_CAUSE`, `HAS_ACTION`, and `VERIFIED_BY` are not traversal edges. The resolution path reads root-cause titles, action titles, and the verification summary.
4. Drop relationships and intermediate nodes outside the `as_of` window (`valid_to` included). Re-projection keeps the earlier `valid_from` on nodes and edges.
5. Resolve hits to Qdrant point IDs and defense-in-depth filter tenant/project.
6. Keep one path per chunk: current, then a path through `RESOLVED_BY`, then `human_approved`, then fewer hops. Merge that list via existing RRF.
7. Synthesis sees `prior_resolution`, `graph_path`, and, on the resolution path, `root_causes`, `actions`, and `verification`. Those fields are not copied onto citations. The `done` event may include `context_graph_root_causes`, `context_graph_actions`, and `context_graph_verification` for the badge.

Request state: `context_graph_used`, `context_graph_result_count`, `context_graph_latency_ms`, `context_graph_degraded`.

## Edge cases

- Disabled flag: no driver, no enqueue, `/health/ready` skips Neo4j, local health is informational.
- Enabled but unreachable: `/health/ready` fails; chat still returns vector results.
- Re-approve same automation run: one `IncidentResolution` row, same `source_name`, no duplicate graph identities.
- Cross-tenant seed: rejected even if Neo4j returned it.
- `as_of` before a later status/resolution: closed facts and closed edges are excluded.
- Question names an issue key: do not add other incidents by token overlap.

## Out of scope

Graphiti/Zep, global GraphRAG, LLM-generated Cypher, graph UI, full connector ontology, MCP graph tools, conversational memory, Neo4j HA, replacing Postgres/Qdrant/LangGraph.
