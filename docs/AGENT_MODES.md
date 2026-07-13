# Agent Modes (A1)

Contexto’s LangGraph chat pipeline supports two retrieval modes. **Pipeline** is the default for production Q&A; **agentic** adds a bounded re-retrieve loop when evidence is weak.

## Pipeline mode (default)

```
gatekeeper → retrieve → rerank → [grade] → synthesis → END
```

| Property | Behavior |
|----------|----------|
| Steps | Fixed DAG; no tool-calling loop |
| Citations | Always via `synthesis_node` + `citation_ids` schema |
| Tenant safety | `tenant_id` / `project_id` on every vector search |
| Max LLM calls (retrieve path) | Gatekeeper optional clarify; retrieval expansion (0–1); synthesis (1) |

Enable optional **grade** step with `RAG_GRADE_EVIDENCE_ENABLED=true` (on in `RAG_PROFILE=staging`).

## Agentic re-retrieve (A2, bounded)

When `rag_grade_evidence_enabled=true`:

1. After rerank, `grade_evidence` checks top chunk score (uses `rerank_score` if present).
2. If below `rag_grade_score_threshold` and `retrieve_pass < rag_max_retrieve_passes` (default 2), graph loops to **retrieve** once more with `force_query_expansion=true`.
3. Flow always ends at **synthesis** (A5) — no direct answers from grade/retrieve.

```
retrieve (pass 1) → rerank → grade ──weak──► retrieve (pass 2) → rerank → grade → synthesis
                      └──strong──────────────────────────────────────────────► synthesis
```

**Anti-patterns (out of scope)**

- Unbounded ReAct / tool loops
- Skipping synthesis for final user-facing answers
- Retrieve without tenant filters

## Verified agent loop (VA1, bounded)

When `rag_verify_enabled=true` (or `research_mode=true`), synthesis is followed by a verification step:

1. `verify` checks whether final answer claims are supported by citation snippets.
2. If faithfulness is below `rag_verify_faithfulness_threshold` and `verify_pass < rag_max_verify_passes`, the graph loops to **retrieve** with a rewritten query based on unsupported claims.
3. If retry budget is exhausted, unsupported claims are removed/annotated and confidence is reduced.

```
synthesis → verify ──needs_retry──► retrieve
                   └────grounded──► END
```

`agent_step` SSE events are emitted for planner/tools/grade/verify so UI can render a live reasoning timeline.

## Research mode (A6 — chat UI)

Enable per message via **Research mode** checkbox in chat (`research_mode: true` on `POST /api/chat`).

- Turns on the **grade → re-retrieve** loop even when `RAG_GRADE_EVIDENCE_ENABLED=false`
- Same bounded 2-pass retrieve as staging profile
- Runs **agent_tools** after retrieve: `search_knowledge` + optional `get_document` by filename hint (max `rag_max_tool_calls`, default 2)
- Merges tool hits with vector retrieval before rerank

## Tool implementations (A4)

Shared module: [`backend/app/rag/knowledge_tools.py`](../backend/app/rag/knowledge_tools.py) — same tenant filters as MCP.

## Configuration

| Setting | Default | Staging profile |
|---------|---------|-----------------|
| `rag_grade_evidence_enabled` | `false` | `true` |
| `rag_llm_grade_enabled` | `false` | `true` |
| `rag_grade_score_threshold` | `0.4` | env |
| `rag_max_retrieve_passes` | `2` | env |
| `rag_verify_enabled` | `false` | `true` |
| `rag_verify_faithfulness_threshold` | `0.6` | env |
| `rag_max_verify_passes` | `1` | env |
| `rag_contextual_retrieval_enabled` | `false` | `true` (C2 at ingest) |

## Observability (A7 partial)

- `node_timings` in agent state (existing)
- Logs: `grade_evidence_complete`, `retrieval_started` with `retrieve_pass`
- SSE: `agent_step` (`step`, `detail`, optional `data`) and `done.verification`
