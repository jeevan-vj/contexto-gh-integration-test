# Project Status

Current branch: `main`

Current milestone: CG-6 context-graph recall (committed)

Completion percentage: unit-tested; daily graph flag still off

---

## Completed (this slice)

- Approved `RESOLVED_BY` paths rank ahead of shorter connector chunks and reach synthesis as `prior_resolution` / `graph_path`. Citations stay Qdrant fields.
- Slack, email, Teams, Confluence, and documents project when the body names an issue key (max 5). `source_code` stays citation-attached.
- Questions with no issue key seed up to 3 incidents from `search_text` (min 2 distinctive tokens). An explicit key does not fuzzy-add others.
- Neo4j Cypher clamps hops to 1..5 and drops closed relationships and intermediate nodes. Re-projection keeps the earlier edge `valid_from`.
- Spec: `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`. Problem note: `docs/engineering/issues.md` (2026-10-02).
- STAB-007 and EVAL-MSP-1 are committed on `main` ahead of this slice.

---

## Verification (2026-10-02)

**Passed**

- `pytest tests/test_context_graph_recall.py tests/test_context_graph_store.py tests/test_context_graph_github.py tests/test_context_graph_retrieval.py tests/test_context_graph_delete.py tests/test_context_graph_e2e.py tests/test_context_graph_rebuild.py tests/test_context_graph_enqueue.py tests/test_context_graph_ab_eval.py tests/test_source_code_synthesis.py tests/test_agents.py` → **93 passed**

**Not run**

- Live `python backend/scripts/ab_eval_context_graph.py --live-neo4j`
- Full backend suite
- Browser chat against a graph-enabled API

---

## Outstanding tasks

1. Next P1: STAB-010 frontend route protection.
2. Re-run live Neo4j A/B before flipping `RAG_CONTEXT_GRAPH_ENABLED` on the daily instance.
3. EVAL-MSP-1 browser click-through is still pending.
4. MEM-3 SoR write-back remains P2 backlog.

---

## End-user login (daily)

- URL: http://127.0.0.1:3000
- Demo account and tenant ids: `docs/eval/ENTERPRISE_MSP_DEMO.md`

---

## Important decisions

- Chat LLM is reported on `/health/ready` but does not 503 (optional). Infra + insecure production config + Neo4j-when-enabled do 503.
- Do not use `get_context_graph_store()` as a ready probe; it fail-softs to null.
- Credential URLs in exception details are redacted; placeholder JWT value is never echoed.
- Daily `RAG_CONTEXT_GRAPH_ENABLED` stays off until a fresh `--live-neo4j` A/B.

---

## Important files

- `backend/app/context_graph/search.py`
- `backend/app/context_graph/schema.py`
- `backend/app/context_graph/projection.py`
- `backend/app/agents/synthesis.py`
- `backend/app/health/ready.py`

---

## Database changes

- None

---

## Next recommended prompt

Implement STAB-010 frontend route protection and auth error handling. Do not enable `RAG_CONTEXT_GRAPH_ENABLED` on the daily instance from the CG-6 commit alone.
