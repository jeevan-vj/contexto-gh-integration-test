# Project Status

Current branch: `main`

Current milestone: R7/R8 ranking controls shipped (diversity + recency)

Completion percentage: Demo ready; STAB-004 done; R7/R8 done; CocoIndex staging GO still open

---

## Completed (this slice)

- **R7/R8 (2026-08-13):** Source diversity caps + source-type-aware recency decay.
  - Pure helpers in [`backend/app/agents/ranking.py`](backend/app/agents/ranking.py)
  - Recency after incident boost in `retrieval_node`
  - Diversity at end of `rerank_node` (even when reranker off)
  - Staging/production profiles enable both flags
- **STAB-004 (prior):** API key RBAC / revoke / project validation
- **Value-prop proof (prior):** [`docs/eval/VALUE_PROP_DEMO.md`](docs/eval/VALUE_PROP_DEMO.md)

---

## Verification (2026-08-13)

**Passed**

- `pytest tests/test_ranking_controls.py tests/test_rag_profile.py tests/test_agents.py -v`
- `pytest tests/test_hybrid_search.py -v` — 1 pre-existing fail unrelated (`qm.modifier` AttributeError on Qdrant client); ranking-related cases passed

**Not run**

- Full backend suite
- Live golden eval with `RAG_PROFILE=staging`
- Staging CocoIndex GO

---

## Important decisions

- Diversity caps apply to the **final shortlist** (post-rerank), not the candidate pool.
- Recency uses half-life by `source_type`; documents/code/wiki = 0 (no decay). Missing timestamps skip decay.
- Cerebras KB patterns: [`docs/CEREBRAS_KB_ALIGNMENT.md`](docs/CEREBRAS_KB_ALIGNMENT.md)

---

## Next steps

1. **STAB-006** (P1): document path traversal + zip slip containment.
2. Or **STAB-007** (P1): real liveness/readiness checks.
3. Operator: CocoIndex staging GO; optional golden eval with ranking flags on.
4. Cerebras follow-ups: Slack canonical threads, hybrid consistency across MCP/tools.

---

## Key files

- `backend/app/agents/ranking.py`
- `backend/app/agents/retrieval.py`
- `backend/app/agents/rerank.py`
- `backend/app/config.py`
- `backend/app/rag/profile.py`
- `backend/tests/test_ranking_controls.py`
- `docs/RAG_TUNING.md`
- `docs/CEREBRAS_KB_ALIGNMENT.md`

---

## Next recommended prompt

```
Implement STAB-006 (document path traversal + zip slip) with TDD: reject encoded/plain `..` and zip absolute/parent paths under tenant/project upload root; add regression tests in test_documents.py / test_api_ingest.py; keep safe nested paths working.
```
