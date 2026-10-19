# Cerebras Knowledge Base Alignment

**Article (canonical reference):** [How we built our knowledge base](https://www.cerebras.ai/blog/how-we-built-our-knowledge-base)  
**Authors:** `@hi_im_isaac_`, `@learnwdaniel`, `@gaozenghao` (Cerebras)  
**First reviewed in Contexto:** 2026-08-06 (agent transcript `d8f6fe64-15ef-4c9e-b890-cb2b45423f98`)  
**Doc updated:** 2026-08-13

## Why this article matters

Cerebras describes an **internal company knowledge system** that integrates systems of record, normalizes evidence, retrieves with hybrid + ranking controls, and serves humans/agents at high volume.

Contexto’s north star is related but narrower: **multi-tenant support memory + incident reasoning** (cited triage / RCA / fix-plan), not a generic employee directory or company wiki. Use Cerebras for **retrieval, freshness, and conversational-memory patterns** — not product-surface parity.

Policy alignment: same stance as ADR-0002 (reference informs direction; do not chase feature-count parity).

## Verdict (short)

| Layer | Following Cerebras? | Notes |
|-------|---------------------|-------|
| Product boundary (SoR integration, not replace chat/tickets) | **Yes** | Matches ADR-0001 |
| Hybrid dense + sparse + RRF + IDF | **Yes (opt-in)** | Implemented; default off; staging profile on |
| Small-model / cloud rerank | **Yes (opt-in)** | FlashRank / Cohere |
| Contextual / parent-child chunking | **Yes (opt-in)** | Config flags |
| Canonical conversational threads + distillation | **Partial** | Teams threads + resolved-chat ingest exist; Slack root-thread fetch still buggy / batch-only |
| Recency decay, per-source caps, diversity | **Yes (opt-in)** | R7/R8 in `agents/ranking.py`; staging/production profiles on |
| Project-as-source-bundle | **No** | Projects are tenant-scoped buckets, not reusable source mappings |
| Bounded retrieval tools for agents | **Partial** | MCP + research tools; not Cerebras-style typed fan-out |
| Unrestricted agent / plugin writers | **Explicitly reject** | Keep bounded LangGraph + tenant isolation |

**Bottom line:** Contexto already follows the **core retrieval architecture** Cerebras describes (hybrid + RRF/IDF + rerank + ranking controls + grounded synthesis). Gaps that still matter for incident memory are **Slack canonical threads** and **consistent hybrid across all search paths**.

---

## Concept map

| Cerebras concept | Contexto today | Status | Where / next |
|------------------|----------------|--------|--------------|
| Integrate Slack, docs, code, tickets as SoR | Connectors: GitHub, Slack, Jira, Confluence, SharePoint, Teams, OneNote + ingest APIs | ✅ Aligned | Keep integrating; do not replace SoRs |
| Normalize → index → retrieve → answer | Ingest → Qdrant → LangGraph retrieve → synthesis with citations | ✅ Aligned | Invariant: synthesis stays citation-bound |
| Dense + sparse retrieval | `rag_hybrid_search_enabled` + fastembed sparse | ✅ Implemented (default off) | Enable via `RAG_PROFILE=staging`; `migrate_hybrid.py` |
| IDF on sparse vectors | Qdrant sparse `modifier=IDF` | ✅ Aligned | `backend/app/vectordb/collections.py` |
| RRF fusion | Qdrant `FusionQuery(fusion=RRF)` | ✅ Aligned | `backend/app/vectordb/search.py` |
| Multi-query / planner merge | Planner node + RRF merge in retrieve | ✅ Partial | Research / planner flags |
| Reranking (small model / API) | FlashRank or Cohere node | ✅ Implemented (default off) | Staging profile |
| Contextual / structured chunking | Contextual prefixes + parent-child | ✅ Implemented (default off) | `RAG_TUNING.md` |
| Slack as **canonical threads** (stable id, full re-fetch) | Batch sync; replies only when `thread_ts != ts` (misses root threads) | ❌ Gap | Fix fetch + stable `slack/{channel}/{thread_ts}` + incremental events |
| Distil Q/A / resolution from threads | Resolved chat ingest (`chat_ingest`); Teams thread memory | 🟡 Partial | Extend Slack distillation + keep raw transcript for lexical hit |
| “Bursting” (same-author message runs) | Not implemented | ❌ Gap | Optional after Slack thread correctness |
| Recency decay (source-type aware) | `apply_recency_decay` after incident boost | ✅ Implemented (opt-in) | `rag_recency_decay_enabled`; half-lives in `ranking.py` |
| Same-incident conflict (Unblocked pattern) | `annotate_source_conflicts` before synthesis | ✅ Implemented (2026-10-02) | Rank decay is separate. Labels require a shared issue key or GitHub ref and a timestamp gap of at least one hour. Reference: [`SOURCE_CONFLICTS.md`](./SOURCE_CONFLICTS.md). |
| Max chunks / diversity per source | `apply_diversity_caps` at end of rerank node | ✅ Implemented (opt-in) | `rag_diversity_caps_enabled`; defaults 2/name, 4/type |
| Neighbor / context expansion post-rerank | Parent-child at ingest only | 🟡 Partial | Expand neighbors after rerank if eval justifies |
| Projects as reusable source bundles | Project = storage/query scope | ❌ Different model | Defer; large architecture change |
| Parallel typed retrieval tools | MCP `search_knowledge` / `ask_contexto`; graph `agent_tools` | 🟡 Partial | Add typed primitives (`search_incidents`, etc.) with tenant filters |
| Query audit / retrieval analytics | Node timings + SSE metrics; no consolidated audit store | 🟡 Partial | STAB / ops backlog later |
| Code: lexical + semantic + incremental hash skip | Code ingest + connector hash skip on some paths | 🟡 Partial | Exact error-string / ripgrep-style search still thin |
| Postgres-as-only vector store | Qdrant | ✅ Intentional deviation | Do not copy Cerebras storage choice |
| Arbitrary plugins writing shared storage | Validated connectors + tenant scoping | ✅ Reject Cerebras-style open plugins | Multi-tenant SaaS invariant |
| `who_knows` expert directory | Out of scope | 🚫 Reject / defer | Maybe later as “who resolved similar incidents” from evidence |

---

## Recommended adoption order (still open)

From the 2026-08-06 review; do **not** re-derive from scratch:

1. Slack canonical thread correctness + incremental events  
2. Slack distillation + lexical retention of raw thread  
3. Wire hybrid consistently (graph, tools, MCP, golden eval)  
4. ~~Source diversity caps + source-type recency scoring~~ ✅ done 2026-08-13 (R7/R8)  
5. Post-rerank context expansion  
6. Shared evidence schema + bounded parallel tool fan-out  
7. Project↔source mappings (only if duplication pain is proven)  
8. Code lexical / incremental semantic improvements  
9. Query audit store for ranker tuning  

Stability / security items (STAB-*) stay ahead of net-new Cerebras features when they conflict.

---

## What not to copy

- Employee directory / “who knows X” as a primary product surface  
- Unbounded ReAct / free-form tool agents that bypass retrieve + tenant filters  
- Replacing Qdrant with a single Postgres embeddings table  
- Open plugin scripts writing into shared multi-tenant indexes  
- Building Slack/Jira/wiki authoring inside Contexto  

---

## Living decision (2026-08-13)

- **Problem:** Cerebras article informed retrieval priorities but lived only in chat history.  
- **Solution:** This doc is the durable reference; roadmap + ADR-0002 link here.  
- **Constraint:** Treat Cerebras like Onyx/Jan — **pattern source**, not parity target. Product spine remains support/incident memory with citations.

### 2026-08-13: R7/R8 ranking controls

- **Decision:** Ship source diversity caps (post-rerank) + source-type recency decay (post-retrieve boost) as opt-in flags; enable on staging/production profiles.
- **Impacted:** `backend/app/agents/ranking.py`, `retrieval.py`, `rerank.py`, `config.py`, `rag/profile.py`
- **Invariant:** Missing timestamps skip decay; documents/runbooks half-life 0; chunk-id dedupe unchanged.
