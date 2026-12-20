# Contexto RAG & Jan-Inspired Improvement Roadmap

Track implementation progress here. Mark items with status: `not_started` | `in_progress` | `done` | `deferred` | `wont_do`.

**References**

- [Jan](https://github.com/janhq/jan) — local chat, OpenAI-compat server, MCP client patterns
- [Contexto vs Onyx gap analysis](./CONTEXTO_VS_ONYX_GAP_ANALYSIS.md) — enterprise RAG benchmark
- [Cerebras KB alignment](./CEREBRAS_KB_ALIGNMENT.md) — [How we built our knowledge base](https://www.cerebras.ai/blog/how-we-built-our-knowledge-base) (retrieval/freshness patterns; not product parity)
- Completed work: Jan-inspired chat resilience + `/v1/chat/completions` (see git history / prior plan)

**Legend**

| Status | Meaning |
|--------|---------|
| ⬜ `not_started` | Not begun |
| 🟡 `in_progress` | Active work |
| ✅ `done` | Shipped and verified |
| ⏸ `deferred` | Postponed with reason |
| 🚫 `wont_do` | Explicitly out of scope |

---

## 0. Completed baseline (do not re-implement)

| ID | Item | Status | Notes |
|----|------|--------|-------|
| B1 | SSE v2 (`status`, structured `error`, `token`, `citation`, `done`) | ✅ `done` | [`backend/app/api/chat.py`](../backend/app/api/chat.py) |
| B2 | Clarify fast-path (skip full graph) | ✅ `done` | Gatekeeper precheck in chat API |
| B3 | Stream cancel (client disconnect + AbortController + Stop UI) | ✅ `done` | Backend + [`use-chat-stream.ts`](../frontend/src/hooks/use-chat-stream.ts) |
| B4 | Shared SSE parser + markdown streaming | ✅ `done` | [`chat-stream-client.ts`](../frontend/src/lib/chat-stream-client.ts), `react-markdown` |
| B5 | Persist citations/confidence/model on messages | ✅ `done` | `ChatMessageDB` columns + sessions API |
| B6 | OpenAI-compat `POST /v1/chat/completions` | ✅ `done` | [`openai_compat.py`](../backend/app/api/openai_compat.py) |
| B7 | Tenant API keys (`ctxo_…`) | ✅ `done` | [`api_keys.py`](../backend/app/api/api_keys.py) |
| B8 | Docs: Jan inbound LLM + outbound API | ✅ `done` | [`AGENTS.md`](../AGENTS.md), [`.env.example`](../.env.example) |
| B9 | Chat UI responsiveness (rAF batching, pinned scroll, memoized markdown) | ✅ `done` | [`use-chat-stream.ts`](../frontend/src/hooks/use-chat-stream.ts), [`chat-interface.tsx`](../frontend/src/components/chat/chat-interface.tsx) |
| B10 | Synthesis JSON leak fix (Ollama ignores streaming format) | ✅ `done` | [`synthesis.py`](../backend/app/agents/synthesis.py), [`assistant-answer.ts`](../frontend/src/lib/assistant-answer.ts) |

---

## 1. Jan-inspired product & integration

*Jan is a chat shell + local API + MCP — not an enterprise RAG reference. Adopt UX and interoperability, not llama.cpp/Tauri.*

| ID | Item | Priority | Status | Owner | Acceptance criteria |
|----|------|----------|--------|-------|---------------------|
| J1 | **Per-project / per-tenant assistants** (custom system prompt / persona) | P1 | ✅ `done` | | `projects.persona_prompt` + [`PersonaSettings`](../frontend/src/components/layout/persona-settings.tsx) |
| J2 | **Model & embedding health in UI** | P1 | ✅ `done` | | [`LlmStatusBanner`](../frontend/src/components/layout/llm-status-banner.tsx) + `/api/llm/status` |
| J3 | **“Index built with model X” banner** | P1 | ✅ `done` | | Index mismatch/info banner in dashboard layout |
| J4 | **Chat “agent mode”** (tool loop: search / ask / optional list docs) | P2 | ✅ `done` | | Research mode → `agent_tools` node (`search_knowledge`, `get_document` hints) |
| J5 | **MCP auth** (API keys / OAuth, no bare `tenant_id`) | P2 | ✅ `done` | | `MCP_REQUIRE_API_KEY` + `CONTEXTO_API_KEY` env; [`app/mcp/auth.py`](../backend/app/mcp/auth.py) |
| MCP-INGEST-1 | **MCP `ingest_text`** (Markdown/plain text write path for Cursor) | P1 | ✅ `done` | | Curator/admin API key; tenant/project scoped; sync job + versioned upsert; no paths/bytes/URLs; [`app/mcp_server.py`](../backend/app/mcp_server.py) `ingest_text` |
| J6 | **Connector “extension” contract** | P3 | ✅ `done` | | [`docs/CONNECTOR_EXTENSION.md`](./CONNECTOR_EXTENSION.md) |
| J7 | **Air-gapped deployment guide** | P2 | ✅ `done` | | [`docs/AIR_GAPPED_DEPLOYMENT.md`](./AIR_GAPPED_DEPLOYMENT.md) |
| LOCAL-PROD-1 | **Durable single-Mac production releases** | P1 | ✅ `done` | | Immutable local releases; external PG/Qdrant/Redis volumes; host uploads/secrets; backup, rollback, restore, and restart verification; [`docs/LOCAL_PRODUCTION_DEPLOYMENT.md`](./LOCAL_PRODUCTION_DEPLOYMENT.md) |
| J8 | **Jan UI parity** (regenerate, edit message, branch) | P3 | ✅ `done` | | Regenerate/edit in [`message-bubble.tsx`](../frontend/src/components/chat/message-bubble.tsx); session branch via chat API |
| J9 | **Contexto CLI v0.1** (ask, auth, doctor, profiles) | P1 | ✅ `done` | | [`docs/CLI.md`](./CLI.md) + `cli/` package + API-key chat/health path |

**Explicitly out of scope (Jan-shaped, not Contexto-shaped)**

| ID | Item | Status | Reason |
|----|------|--------|--------|
| JX1 | Rebuild as Tauri desktop app | 🚫 `wont_do` | Contexto is multi-tenant web RAG |
| JX2 | Replace Qdrant with Jan/llama.cpp stack | 🚫 `wont_do` | Different product layer |

---

## 2. Embeddings & vector index

*Structural approach is correct: same `get_embeddings()` for ingest and query, separate from chat LLM. Improve ops, chunking, and retrieval features.*

### 2.1 Architecture assessment (reference only)

| Check | Current state | Verdict |
|-------|---------------|---------|
| Ingest uses `embed_documents` | [`upsert_chunks`](../backend/app/ingestion/common.py) | ✅ Correct |
| Query uses `embed_query` | [`retrieval_node`](../backend/app/agents/retrieval.py) | ✅ Correct |
| Chat LLM ≠ embedding model | `llm_provider` vs `embedding_provider` | ✅ Correct |
| Collection dimension guard | [`ensure_collection`](../backend/app/vectordb/collections.py) | ✅ Correct |
| Delete-before-upsert per source | `delete_chunks_by_source` | ✅ Correct |
| Jan `generic_openai` for chat only | User must configure embed provider separately | ⚠️ Document (J7, E1) |

### 2.2 Implementation backlog

| ID | Item | Priority | Status | Owner | Acceptance criteria |
|----|------|----------|--------|-------|---------------------|
| E1 | **Embedding ops doc** (model change → full re-index) | P1 | ✅ `done` | | [`docs/EMBEDDING_OPS.md`](./EMBEDDING_OPS.md) |
| E2 | **Store embedding model version on tenant/project** | P1 | ✅ `done` | | `tenants.index_embedding_*` + update on `upsert_chunks` |
| E3 | **Re-index job** (re-embed all sources for tenant) | P2 | ✅ `done` | | `POST/GET /api/ingest/reindex`; Celery `process_reindex_job` |
| E4 | **Query embedding cache** | P3 | ✅ `done` | | [`embedding_cache.py`](../backend/app/llm/embedding_cache.py) wraps `embed_query` in `get_embeddings()` |
| E5 | **Async embed workers for large ingest** | P2 | ✅ `done` | | `ASYNC_INGEST_*`; Celery `process_document_ingest`; status `queued` |
| E6 | **Probe embeddings in `/health` or `/api/llm/models`** | P1 | ✅ `done` | | `GET /api/llm/status` + `GET /api/llm/index-metadata/{tenant_id}` |
| E7 | **Validate Jan does not serve embeddings** | P2 | ✅ `done` | | Documented in [`EMBEDDING_OPS.md`](./EMBEDDING_OPS.md) |

### 2.3 Chunking & ingest quality

| ID | Item | Priority | Status | Owner | Acceptance criteria |
|----|------|----------|--------|-------|---------------------|
| C1 | **Align chunk sizes** (900 vs 1500 inconsistency) | P1 | ✅ `done` | | `rag_chunk_size` / `rag_chunk_overlap` in config + ingest |
| C2 | **Contextual retrieval** (prepend doc/section title to chunk text) | P1 | ✅ `done` | | [`app/ingestion/contextual.py`](../backend/app/ingestion/contextual.py); embed prefix, raw `chunk_text` |
| C3 | **Multipass / parent-child chunks** | P3 | ✅ `done` | | `rag_parent_child_chunks_enabled`; summary chunks in [`chunking.py`](../backend/app/ingestion/chunking.py) |
| C4 | **More document formats** (DOCX, HTML, PPTX) | P2 | ✅ `done` | | HTML, DOCX, PPTX in [`documents.py`](../backend/app/ingestion/documents.py) |
| C5 | **Sentence-aware chunker** | P3 | ✅ `done` | | `RAG_CHUNK_STRATEGY=sentence` in [`chunking.py`](../backend/app/ingestion/chunking.py) |

---

## 3. Retrieval stack (hybrid, KG, rerank)

*Features exist but default **off** in [`config.py`](../backend/app/config.py). Turning them on in staging and measuring is higher leverage than new code.*

| ID | Item | Priority | Status | Owner | Acceptance criteria |
|----|------|----------|--------|-------|---------------------|
| R1 | **Enable hybrid search in staging** | P0 | ✅ `done` | | `RAG_PROFILE=staging`; run `migrate_hybrid.py` if needed |
| R2 | **Enable reranker in staging** | P0 | ✅ `done` | | Via staging profile; see [`RAG_TUNING.md`](./RAG_TUNING.md) |
| R3 | **Enable KG in staging** | P1 | ✅ `done` | | Staging profile enables KG; enqueue gated on `rag_kg_enabled` |
| R4 | **Golden-set eval harness** | P0 | ✅ `done` | | [`golden_eval_cases.json`](../backend/data/golden_eval_cases.json), `run_golden_eval.py` |
| EVAL-MSP-1 | **Enterprise MSP fixture (two customers, three projects)** | P1 | ✅ `done` | | Apex L2 user, Harbour Bank + Metro Health, ingest + isolation eval. [`ENTERPRISE_MSP_DEMO.md`](./eval/ENTERPRISE_MSP_DEMO.md), `e2e_enterprise_msp.py` |
| R5 | **Tune `rag_score_threshold` / top_k** | P1 | ✅ `done` | | Baselines in [`RAG_TUNING.md`](./RAG_TUNING.md) |
| R6 | **Production feature-flag profile** | P1 | ✅ `done` | | `RAG_PROFILE=production` in `app/rag/profile.py` |
| R7 | **Source diversity caps** | P1 | ✅ `done` | | `apply_diversity_caps` in [`ranking.py`](../backend/app/agents/ranking.py); end of `rerank_node`; staging/production on |
| R8 | **Source-type recency decay** | P1 | ✅ `done` | | `apply_recency_decay` after incident boost in `retrieval_node`; half-lives JSON override |
| UG-1 | **Same-incident conflict labels** | P1 | ✅ `done` | | Shared issue key or GitHub ref plus a timestamp gap of at least one hour sets `freshness` `current`/`older` on the synthesis evidence payload only. Prompt forbids merging those facts. Undated siblings stay unlabeled. No Glean item ACL. Reference: [`SOURCE_CONFLICTS.md`](./SOURCE_CONFLICTS.md). |
| CG-1 | **Neo4j incident context graph** | P1 | ✅ `done` | | Rebuildable Neo4j projection of `jira_issue` + approved `resolved_incident`; tenant-safe temporal traversal; vector+graph RRF; citations stay Qdrant-only. Spec: [`INCIDENT_CONTEXT_GRAPH_SPEC.md`](./INCIDENT_CONTEXT_GRAPH_SPEC.md), ADR-0004 |
| CG-2 | **GitHub + issue-keyed documents** | P1 | ✅ `done` | | Project `github_issue` / `github_pr` and documents whose `issue_key` or `source_name` matches an issue key |
| CG-3 | **Code/config evidence** | P1 | ✅ `done` | | Attach `source_code` citation/evidence chunks onto resolution and PR nodes without LLM extraction |
| CG-4 | **Graph metrics in chat** | P1 | ✅ `done` | | Expose `context_graph_*` on SSE `done` + `agent_trace`; non-citation UI badge |
| CG-5 | **Delete / reconcile** | P1 | ✅ `done` | | Close temporal graph facts on `delete_chunks_by_source`; fail-soft if Neo4j is down |
| CG-OPS | **Live Neo4j solidity** | P1 | ✅ `done` | | Live A/B `--live-neo4j`; `/health/ready`; restore fail-closed; rebuild hydrates `source_code` citations. Code default stays off. |
| CG-6 | **Recall: path in synthesis, body links, text seeds** | P1 | ✅ `done` | | Approved `RESOLVED_BY` paths rank first and reach the prompt as `prior_resolution` (not a citation). Body-linked slack/email/Teams/Confluence/docs project on issue keys in the text without replacing the ticket identity. Questions with no key seed from `search_text`. Neo4j hop depth and closed edges match the in-memory store. |
| CG-7 | **Directed incident retrieval** | P1 | ✅ `done` | | Two patterns: incident to its evidence, and incident through `RESOLVED_BY` to the approved evidence. `BELONGS_TO` stays on the projection and is not walked. Root-cause, action, and verification strings reach the prompt and the chat badge. Citations stay Qdrant fields. |

---

## 4. Agentic RAG (graph evolution)

*Today: fixed DAG `gatekeeper → retrieve → rerank → synthesis`. Correct for governed Q&A; not a multi-step agent loop.*

### 4.1 Current vs target

| Pattern | Contexto today | Target option |
|---------|----------------|---------------|
| Fixed pipeline | ✅ Yes | Keep as default mode |
| Query expansion (2nd embed+search) | ✅ Heuristic in retrieval | Keep |
| LLM-driven multi-step retrieve | ❌ No | Bounded loop (A2) |
| Tool-calling (MCP parity in chat) | ❌ MCP external only | Agent mode (J4) |
| Self-grade evidence → re-retrieve | ❌ No | Grade node (A2) |

### 4.2 Implementation backlog

| ID | Item | Priority | Status | Owner | Acceptance criteria |
|----|------|----------|--------|-------|---------------------|
| A1 | **Design doc: agent modes** (`pipeline` vs `agentic`) | P1 | ✅ `done` | | [`docs/AGENT_MODES.md`](./AGENT_MODES.md) |
| A2 | **`grade_evidence` node** + conditional re-retrieve (max 2) | P1 | ✅ `done` | | `grade_evidence_node` + `rag_max_retrieve_passes`; on in staging |
| A3 | **Planner node** (optional query decomposition) | P2 | ✅ `done` | | `planner` node; research + `RAG_PLANNER_ENABLED`; RRF merge in retrieve |
| A4 | **Tool definitions in graph** (`search_knowledge`, `get_document`) | P2 | ✅ `done` | | [`knowledge_tools.py`](../backend/app/rag/knowledge_tools.py) + `agent_tools` node |
| A5 | **Synthesis-only final step** (no tool answer without citations) | P1 | ✅ `done` | | Grade loop always routes to `synthesis`; no bypass |
| A6 | **UI toggle: Pipeline / Research mode** | P2 | ✅ `done` | | Chat **Research mode** checkbox → `research_mode` + grade loop |
| A7 | **Metrics: retrieve iterations, tool calls** | P2 | ✅ `done` | | `retrieve_pass`, `tool_call_count` on SSE `done`; `node_timings` |
| A8 | **Bounded Tavily web-search fallback** | P1 | ✅ `done` | | Opt-in fallback runs only after weak KB evidence exhausts bounded retrieval; normalized HTTPS snippets still flow through synthesis |
| A9 | **Per-message explicit web search** | P1 | ✅ `done` | | Composer selection combines KB + web evidence once, is policy/config gated, and resets after payload capture |

**Anti-patterns to avoid**

- Unbounded ReAct loops (cost + latency + citation drift)
- Letting the model answer without passing through synthesis + citation mapping
- Tool calls without `enforce_tenant_access` on every search

---

## 5. Platform, security & ops (from gap analysis)

| ID | Item | Priority | Status | Owner | Acceptance criteria |
|----|------|----------|--------|-------|---------------------|
| P1 | **Authenticate `GET /ingest/status/{job_id}`** | P1 | ✅ `done` | | JWT + `enforce_tenant_access`; tests in `test_api_ingest_status_auth.py` |
| P2 | **Structured errors (`ContextoError` + codes)** | P2 | ✅ `done` | | [`app/errors.py`](../backend/app/errors.py) + FastAPI handler |
| P3 | **Rate limiting** (chat + API keys) | P2 | ✅ `done` | | Per-tenant `/api/chat` + OpenAI-compat; `RATE_LIMIT_*` |
| P4 | **GitHub Actions CI** (pytest + vitest + e2e) | P1 | ✅ `done` | | [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) |
| P5 | **OIDC / SSO** | P3 | ✅ `done` | | [`docs/OIDC_SSO.md`](./OIDC_SSO.md); `/api/auth/oidc/*` + login SSO button |
| P6 | **RBAC** (curator/admin) | P3 | ✅ `done` | | `user_tenants.role`; ingest=curator+; admin APIs; `PATCH .../members/{id}/role` |
| P7 | **Prompt-injection hygiene (synthesis)** | P1 | ✅ `done` | | SystemMessage vs HumanMessage split; all evidence/attachments/history marked untrusted; tests in `test_prompt_injection_guards.py`; notes in [`docs/engineering/issues.md`](./engineering/issues.md) |
| STAB-010 | **Frontend route protection and auth errors** | P1 | ✅ `done` | | Anonymous `/dashboard` redirects to `/login`. `apiFetch` throws `ApiError` and clears the local session on 401. Sign-out clears the token and session cookie. Login shows backend `detail` as text. |

---

## 5b. Generic Chat across authorized workspaces (GC1)

| ID | Item | Priority | Status | Owner | Acceptance criteria |
|----|------|----------|--------|-------|---------------------|
| GC1 | **Generic Chat / all authorized workspaces** | P1 | ✅ `done` | | JWT-only `scope_mode=all_authorized`; server-derived memberships; persistent generic sessions; no attachments/API keys; labelled citations; embedding-incompatible tenants skipped; tests in [`backend/tests/test_generic_chat.py`](../backend/tests/test_generic_chat.py) + frontend `chat-request.test.ts`; migration [`0002_chat_session_scope`](../backend/alembic/versions/0002_chat_session_scope.py) |

**Out of scope for GC1:** OpenAI-compat / CLI / MCP generic mode, API-key multi-tenant keys, project-level ACLs, attachments in generic chat, resolve-to-memory for generic sessions.

**2026-08-14 implementation notes (GC1)**

- Decision: query scope is always resolved server-side from JWT memberships (`app/security/query_scope.py`); client never supplies tenant allow-lists.
- Multi-tenant retrieval uses Qdrant `MatchAny` + post-filter + tenant-balanced merge so one customer cannot monopolize evidence.
- Conflicting facts (e.g. different prod URLs) stay scoped in synthesis via multi-workspace instructions + citation `tenant_name`/`project_name`.
- Embedding-incompatible tenants are skipped with an SSE `status` stage=`scope` warning rather than mixed-vector search.
- Generic sessions cannot be resolved into memory (no destination tenant).

---

## 6. Suggested implementation waves

### Wave 1 — Measure before building (1–2 weeks)

| Order | IDs | Goal |
|-------|-----|------|
| 1 | R1, R2, R4 | Turn on hybrid + rerank; run golden eval |
| 2 | R5, R6 | Tune thresholds; production flag profile |
| 3 | E6, J3, E1 | Embedding health + ops documentation |

### Wave 2 — Retrieval quality (2–3 weeks)

| Order | IDs | Goal |
|-------|-----|------|
| 1 | C1, C2 | Chunk consistency + contextual retrieval |
| 2 | R3 | KG on in staging; eval impact |
| 3 | A1, A2, A5 | Bounded agentic re-retrieve |

### Wave 3 — Product & integration (3–4 weeks)

| Order | IDs | Goal |
|-------|-----|------|
| 1 | J1, J2, J7 | Personas + health UI + air-gap guide |
| 2 | J4, J5, A4 | Agent mode + MCP auth alignment |
| 3 | E3, E5 | Re-index + async embed (if scale requires) |

### Wave 4 — Enterprise hardening

| Order | IDs | Goal |
|-------|-----|------|
| 1 | P1, P4 | Security + CI |
| 2 | P2, P3 | Errors + rate limits |
| 3 | C4, P5, P6 | Formats + authz (as needed) |

---

## 7. Progress summary (update weekly)

| Area | Total | Done | In progress | Not started |
|------|-------|------|-------------|-------------|
| Baseline (B*) | 10 | 10 | 0 | 0 |
| Jan (J*) | 8 | 8 | 0 | 0 |
| Embeddings (E*) | 7 | 6 | 0 | 1 |
| Chunking (C*) | 5 | 5 | 0 | 0 |
| Retrieval (R*) | 6 | 6 | 0 | 0 |
| Agentic (A*) | 9 | 9 | 0 | 0 |
| Platform (P*) | 6 | 6 | 0 | 0 |
| **Backlog total** | **41** | **41** | **0** | **0** |

*Baseline B1–B10 already done; backlog counts only open work.*

---

## 8. How to update this doc

1. Pick an ID (e.g. `R1`).
2. Set **Status** in the table to `in_progress` while working.
3. On merge, set to `done` and add a **Notes** column link (PR, commit, or doc).
4. Refresh **§7 Progress summary** counts.
5. Optional: add a dated changelog subsection below.

### Changelog

| Date | Change |
|------|--------|
| 2026-06-04 | Initial roadmap from Jan/RAG/embeddings/agentic review |
| 2026-06-04 | Wave 1 TDD: R4/R6, E1/E2/E6/E7, C1, P1, R1/R2/R5; J3 API only |
| 2026-06-04 | Wave 1 complete: R3, J2/J3 UI banners, KG enqueue tests, duplicate `kg.py` fix |
| 2026-06-04 | Wave 2: C2 contextual retrieval, A1 doc, A2 grade_evidence loop, A5 enforced |
| 2026-06-04 | Wave 3: J1 personas, J7 air-gap, J5 MCP auth, A6 research mode UI |
| 2026-06-04 | Wave 3/4: J4/A4 agent_tools, A7 metrics, E3 reindex, P4 CI |
| 2026-06-04 | Wave 4: P2/P3 errors+rate limit, E5 async ingest, C4 HTML/DOCX, A3 planner, J6 connector doc |
| 2026-06-04 | E4 embedding cache, C4 PPTX, J8 regenerate/edit UI + session branch API |
| 2026-06-04 | Roadmap complete: C3/C5 chunking, P5 OIDC, P6 RBAC |
| 2026-06-04 | Post-roadmap: chat UI perf (B9), synthesis JSON streaming filter (B10), Ollama model-match fix, `RAG_KG_ENABLED` dev guidance |
| 2026-07-13 | VA1 shipped: verified agent loop (`verify` node), LLM grader rewrite, SSE `agent_step`, groundedness UI/persistence |
| 2026-07-13 | Multi-mode platform shipped: `agent_mode`, mode router nodes, strict policy mode, knowledge-gap/fix-plan/incident/tutor outputs, mode-aware SSE/UI |
| 2026-07-14 | Connector delta architecture shipped: `ConnectorSyncItem` ledger, PAT/API-key instance creation, Jira/Confluence cursor polling retrofit, Azure DevOps + SharePoint syncers, and frontend token setup flows. Decision record documented in `docs/CONNECTOR_EXTENSION.md`. |
| 2026-07-15 | Local-first readiness shipped: `GET /api/local/health` with tenant/project checks (DB, Qdrant, provider probes, index mismatch, indexed chunk presence, latest ingest/reindex) and dashboard warning/error panel wiring. |
| 2026-07-15 | IA1 started: Jira-first incident automation P0 spec/TDD slice opened (`docs/INCIDENT_AUTOMATION_P0_SPEC.md`) covering webhook triggers, approval/write-back, and `resolved_incident` memory. |
| 2026-07-15 | IA1 complete: Jira event catalog + webhook dispatch, Jira prompt shaping, run approval endpoint, optional Jira comment write-back, `IncidentResolution` model, `resolved_incident` retrieval boost, and regression tests for existing GitHub automation paths. |
| 2026-08-06 | P0 stability wave complete for STAB-001/002/003: signed connector OAuth state + authorize auth gate, fail-closed GitHub/Jira webhook verification with `APP_ENV`, and OIDC ID-token verification with exchange-code redirect (`/login?code=` + `POST /api/auth/oidc/exchange`). |
| 2026-08-06 | Contexto CLI v0.1 shipped: `cli/` Typer package with positional `ask`, stream/citations/json output, profile/env config precedence, `login`/`whoami`/`context`/`projects`/`doctor`, and backend API-key auth for `/api/chat` + `/api/local/health` plus `agent_mode` passthrough in `/v1/chat/completions`. |
| 2026-08-06 | Added `backend/scripts/start_backend_local.sh` utility to bootstrap local env defaults, optionally start infra, and run backend in one command for CLI/chat workflows. |
| 2026-08-06 | Added Cursor slash command `bootstrap-backend` at `.cursor/commands/bootstrap-backend.md` to run backend bootstrap/start flows from chat with default/quick/auth-disabled modes. |
| 2026-08-06 | A8 shipped: opt-in Tavily fallback after bounded weak-evidence retrieval, HTTPS-only normalized citations, provider degradation to KB-only synthesis, and additive SSE metadata. |
| 2026-08-06 | A9 shipped: per-message Web search tools menu/chip, request passthrough and reset, pre-stream config/policy rejection, and one-pass KB plus web synthesis routing. |
| 2026-08-13 | CI-IDX-1..3: SharePoint docs via canonical indexing; dual-write CocoIndex shadow pilot + strict mode; go/no-go harness/doc (staging GO still pending). |
| 2026-08-13 | Documented future callable surface: Teams/Slack ask bots (TRIG-1..3) as thin adapters over `/v1/chat/completions` — distinct from M365-4 Teams thread ingest. |
| 2026-08-13 | STAB-004: API key create/list/revoke require curator/admin; project_id tenant ownership validated; revoke endpoint; project-scoped keys cannot widen via headers (`deps_chat_auth.resolve_tenant_project`). |
| 2026-08-13 | STAB-006: path containment for local document storage/serve + zip-slip rejection on source-code ingest (`app/storage/path_safety.py`). |
| 2026-08-13 | P7 prompt-injection hygiene: synthesis `SystemMessage`/`HumanMessage` split; all evidence/attachments/history untrusted; `test_prompt_injection_guards.py`. |
| 2026-08-14 | Chat performance foundations added: independent main/thread Zustand stream stores, rAF delta scheduler, incremental markdown splitting, pinned-scroll helpers, performance marks, and codified frontend budgets. Chat-interface integration remains a separate slice. |
| 2026-08-14 | LOCAL-PROD-1 shipped: localhost-only production infrastructure reuses external data volumes; immutable native releases are managed by launchd because Zscaler denies registry blobs; pre-release PG/Qdrant/uploads backups, credential rotation, rollback/restore, and persistence verification are scripted. |

---

## 9. Verified Agent Loop (VA1)

| ID | Item | Priority | Status | Owner | Acceptance criteria |
|----|------|----------|--------|-------|---------------------|
| VA1 | **Claim-verified agent loop + reasoning trace** | P0 | ✅ `done` | | LLM grade rewrite + verify node with bounded re-retrieve; SSE `agent_step`; UI groundedness panel; persisted `agent_trace_json`; tests in backend + vitest |

---

## 10. Multi-mode agent platform

| ID | Item | Priority | Status | Owner | Acceptance criteria |
|----|------|----------|--------|-------|---------------------|
| MM1 | Agent mode platform (`agent_mode`, resolver, UI picker, backcompat) | P0 | ✅ `done` | | `agent_mode` request/state, centralized mode capabilities, mode picker replacing research checkbox |
| MM2 | SSE mode contract (`agent_step.mode`, `done.agent_mode`) | P0 | ✅ `done` | | Non-breaking payload extensions in backend + parser/hooks |
| MM3 | Triage mode | P1 | ✅ `done` | | Structured follow-up questions before deep retrieval |
| MM4 | Root-cause mode | P1 | ✅ `done` | | `root_causes[]` output in mode summary |
| MM5 | Fix-plan mode | P1 | ✅ `done` | | `fix_steps`, `risk_level`, `rollback_plan`, `test_plan` |
| MM6 | Knowledge-gap mode | P1 | ✅ `done` | | `missing_topics`, `candidate_sources`, `ingestion_tasks` |
| MM7 | Policy/compliance mode | P1 | ✅ `done` | | strict policy retrieval filtering + insufficient evidence fallback |
| MM8 | Incident commander mode | P2 | ✅ `done` | | timeline + hypotheses + 30 minute plan + status draft |
| MM9 | Onboarding tutor mode | P2 | ✅ `done` | | lesson plan + quiz + recommended docs |

---

## 11. Quick decision log

Record trade-offs here so future work stays consistent.

| Date | Decision | Rationale |
|------|----------|-----------|
| 2026-06-04 | Default graph stays **pipeline**, not full ReAct | Predictable citations, tenant safety, lower cost |
| 2026-06-04 | Jan used for **interop + UX**, Onyx for **RAG depth** | Jan is not a KB/RAG product |
| 2026-06-04 | Embeddings: fix **chunking + ops** before new embed providers | Same-model ingest/query already correct |
| 2026-06-04 | Filter synthesis JSON at stream time, not only at parse time | Ollama models ignore delimiter format; tokens were leaking to UI |
| 2026-06-04 | Frontend `normalizeAssistantAnswer()` as defense-in-depth | Cleans legacy JSON in history + live bubble |
| 2026-07-13 | Replaced boolean `research_mode` UX with `agent_mode` picker (kept API backcompat) | Supports multiple bounded operating modes without branching API surface |
| 2026-07-14 | Chose connector delta ledger (`ConnectorSyncItem`) + delete-by-source semantics over deterministic vector IDs | Lower migration risk, compatible with existing upsert/delete pipeline, still supports hash-skip + reconciliation |
| 2026-07-15 | Added local health aggregator endpoint instead of adding isolated checks in multiple routes | Single tenant-scoped contract reduced UI/API drift and made local troubleshooting predictable |
| 2026-08-06 | Replaced OIDC `?token=` redirect with short-lived exchange-code flow and enforced signed state/nonces | Prevents query-token exposure and validates ID tokens against issuer/audience/signature before login issuance |
| 2026-08-06 | Built CLI as thin client over existing chat/health APIs and normalized argv (`contexto \"...\"` -> `contexto ask`) | Preserved SSE contract and tenant/auth policy while enabling terminal-first workflows without duplicating RAG logic |
| 2026-08-06 | Added workflow activation layer (`HANDOFF.md`, ADR/issue scaffolds, slash-command ritual set, smoke-first verify path) | Reduced repeated planning overhead and made session continuity/repo memory explicit for new agents |
| 2026-08-06 | Tavily is a single-pass fallback after graded KB retrieval is exhausted; strict policy mode never routes externally | Preserves tenant KB priority, bounded graph execution, policy-only grounding, and synthesis-owned final answers |
| 2026-08-06 | Explicit per-message web search runs after the first KB pass and fails closed when unavailable | Preserves combined tenant-KB grounding while making the user's current-data intent deterministic, bounded, and visible |
| 2026-08-06 | Cerebras KB blog used as retrieval-pattern reference (hybrid/RRF/rerank/threads/recency) | Informs ranking + conversational memory; does not change product boundary (ADR-0001) |
| 2026-08-13 | Documented Cerebras alignment in [`CEREBRAS_KB_ALIGNMENT.md`](./CEREBRAS_KB_ALIGNMENT.md) | Durable concept map: follow core hybrid stack; close Slack-thread + recency/diversity gaps; reject directory/plugin/parity chase |
| 2026-08-13 | R7/R8: diversity caps + source-type recency decay | Caps after rerank; decay after retrieve boost; docs/runbooks half-life 0; staging/production profiles enable both |
| 2026-08-13 | Future Teams/Slack “ask Contexto” bots documented as TRIG-1..3 (thin API adapters), not as new agent graph or chat SoR | Keeps ADR-0001 boundary; separates M365-4 ingest from callable trigger surfaces |
| 2026-08-14 | Future production-grade resolution capture documented as MEM-1..3 | Preserve the existing resolved-chat MVP while planning human-approved, structured, evidence-backed memory instead of an LLM wiki or automatic learning from unfinished chats |
| 2026-08-14 | FP\* chat performance initiative opened (extends B9) | Isolated stream store, incremental markdown, cursor pagination, optimistic done IDs, bootstrap cache, production Next build, deterministic perf budgets |
| 2026-08-14 | FP1–FP7 shipped | Save-before-done SSE metadata; session message cursor API + index; windowed transcript (TanStack Virtual blocked by npm 403 — used content-visibility + soft window); dashboard gzip 174.2 KB |
| 2026-08-16 | CG-1: Neo4j as rebuildable incident projection | Postgres canonical; Qdrant evidence index; Neo4j Community for typed temporal incident paths only. Keep `RAG_KG_ENABLED` separate. |
| 2026-08-16 | MEM-1/2 + CG-2..5 | Chat draft/approve feeds `IncidentResolution`; GitHub/docs/code project into the graph; SSE metrics + temporal close-on-delete. Live Neo4j still blocked by Zscaler. |
| 2026-08-25 | Neo4j Community actually starts in isolated + daily infra | `start_dev_infra` pins/starts `:7688`; prod Bolt `:7687` with graph flag off. Image cached via `public.ecr.aws/docker/library/neo4j:5.26.0-community`. Neo4j service must not ingest the app env file. |
| 2026-08-26 | CG-OPS: live Neo4j eval + ready/restore/rebuild contracts | Isolated `--live-neo4j` A/B recalled prior resolution. `/health/ready` probes Bolt when the flag is on. Daily enable is an env flip after eval. |
| 2026-08-26 | EVAL-MSP-1: tenant=customer, project=system | Additive Apex MSP fixture (Harbour Bank + Metro Health). ShopMax stays the single-retailer demo. Isolation via `forbid_keywords`. |
| 2026-09-02 | STAB-007: real `/health/ready` | Postgres, Qdrant, Redis, production config fail closed; chat LLM optional; Neo4j still flag-gated. Distinct from tenant-scoped `GET /api/local/health`. |
| 2026-10-02 | CG-6: graph recall uses the path | Synthesis sees approved resolution paths. Body text can link slack/email/docs to an issue. Token overlap seeds incidents when the question has no key. Daily flag stays off until a fresh `--live-neo4j` A/B. |
| 2026-12-15 | CG-7: directed incident retrieval | The undirected 3-hop walk crossed the project hub. Retrieval now uses two directed patterns and returns the stored resolution facts. Daily `RAG_CONTEXT_GRAPH_ENABLED` stays false until a fresh `--live-neo4j` A/B. |
| 2026-10-02 | UG-1: Unblocked-style conflict labels, not Glean ACL | Recency decay reorders chunks. It does not stop synthesis from blending a stale note with a newer ticket for the same issue. Label that pair in the prompt. Leave per-item source permissions for a later slice. |
| 2026-10-20 | STAB-010: dashboard route protection and typed API errors | Missing `contexto_session` cookie redirects `/dashboard` to login. `apiFetch` throws `ApiError`. 401 clears local auth. 403 stays signed in. Login renders backend `detail` as text. |

---

## 12. Local-first diagnostics

| ID | Item | Priority | Status | Owner | Acceptance criteria |
|----|------|----------|--------|-------|---------------------|
| LH1 | Local health self-test endpoint + dashboard panel | P1 | ✅ `done` | | New `GET /api/local/health` with tenant/project validation and ordered checks; frontend banner consumes warnings/errors from endpoint; backend + frontend focused tests pass |

---

## 13. Jira incident automation (P0)

| ID | Item | Priority | Status | Owner | Acceptance criteria |
|----|------|----------|--------|-------|---------------------|
| IA1 | Jira-first incident automation (`jira` webhook events -> automation run -> human approval -> optional Jira write-back -> canonical incident memory) | P0 | ✅ `done` | | `POST /api/webhooks/jira` dispatches configured automations, approved runs can optionally post Jira comments, `resolved_incident` memory is persisted/retrievable, and GitHub automation behavior remains unchanged |

---

## 14. Microsoft 365 incremental sync

| ID | Item | Priority | Status | Notes |
|----|------|----------|--------|-------|
| M365-0 | ADR/spec, connector RBAC, sync lock, Alembic baseline | P1 | ✅ `done` | ADR-0003, `docs/M365_INCREMENTAL_SYNC_SPEC.md`, STAB-005/008/009 foundations |
| M365-1 | Vector correctness + gated CocoIndex pilot | P1 | ✅ `done` | `app/indexing/versioned_upsert.py`, `cocoindex_pilot.py`, E8–E10 |
| M365-2 | Shared Microsoft Graph foundation | P1 | ✅ `done` | `app/connectors/graph/*`, discovery APIs |
| M365-3 | SharePoint documents + modern pages | P1 | ✅ `done` | delta + `sharepoint_page`, per-instance auth |
| M365-4 | Teams channel thread memory | P2 | ✅ `done` | `teams_thread`, polling + optional webhook incremental |
| M365-5 | OneNote section polling | P2 | ✅ `done` | `onenote_page`, delegated OAuth |
| M365-UI | Teams/OneNote setup pickers | P1 | ✅ `done` | OAuth → discovery checkboxes → PATCH `teams_channels` / `onenote_sections`; delegated `auth_mode` |
| E8 | Index fingerprint on tenant | P1 | ✅ `done` | `tenants.index_fingerprint` + Alembic `0001` |
| E9 | Versioned vector replacement | P1 | ✅ `done` | stable point IDs + `source_revision` cleanup |
| E10 | Connector-aware canonical indexing | P1 | ✅ `done` | `CanonicalSourceRecord` + CocoIndex pilot gate |
| CI-IDX-1 | Harden versioned path (SharePoint docs → canonical, `source_updated_at`, delete failure logs, legacy flag) | P1 | ✅ `done` | SharePoint docs via `index_canonical_record`; `INDEXING_USE_LEGACY_DELETE_BEFORE` wired |
| CI-IDX-2 | Real dual-write shadow pilot | P1 | ✅ `done` | `COCOINDEX_PILOT_COLLECTION` + `COCOINDEX_PILOT_STRICT`; parameterized `upsert_chunks_versioned` |
| CI-IDX-3 | Staging go/no-go harness | P1 | ✅ `done` | [`docs/indexing/COCOINDEX_PILOT_GONOGO.md`](indexing/COCOINDEX_PILOT_GONOGO.md); `scripts/run_cocoindex_pilot_eval.py` — staging sign-off still pending |

**2026-08-06 implementation notes**

- Per-instance Graph credentials with env fallback; project-scoped auth (no Microsoft item ACL trim in v1).
- Cursor/delta advances only after successful scope indexing; duplicate sync returns HTTP 409.
- CocoIndex remains opt-in via `COCOINDEX_PILOT_ENABLED`; versioned upsert is default production path until pilot gates pass in staging benchmarks.

**2026-08-12 implementation notes**

- Teams/OneNote connector setup UI wired to discovery APIs; SharePoint textarea setup unchanged.
- OAuth default + PATCH of M365 scopes set `auth_mode: delegated` so Graph `/me` discovery works.

**2026-08-13 implementation notes (CI-IDX harden)**

- Replaced CocoIndex import stub with dual-write shadow pilot; production write always uses versioned upsert.
- SharePoint drive documents extract text then index via `CanonicalSourceRecord` (preserves Graph `source_updated_at`).
- Go/no-go gates documented; contract mode green in CI; live staging GO still required before enablement.

---

## 15. Future: callable trigger surfaces (Teams / Slack agents)

> **Status:** backlog only — not scheduled. Documents product-aligned options so we do not reinvent chat platforms or confuse Teams **ingest** with Teams **ask**.

### Product framing (ADR-0001)

Contexto stays callable memory infrastructure. Asking Contexto **from** Teams/Slack is an integration/trigger path (same spine as UI / `/v1/chat/completions` / CLI / MCP). It must **not** turn Contexto into a Teams/Slack replacement or a free-form multi-agent bot product.

Today:
- **Teams connector (M365-4)** = ingest channel threads → `teams_thread` memory for retrieval.
- **Ask surfaces** = web chat, OpenAI-compat API, CLI, MCP.
- **Missing** = Bot Framework / `@Contexto` mention / Teams DM agent.

### Backlog

| ID | Item | Priority | Status | Notes |
|----|------|----------|--------|-------|
| TRIG-1 | **Teams bot adapter** (Azure Bot + Teams app → Contexto RAG) | P3 | `backlog` | Thin client: map Teams team/channel/user → `tenant_id`/`project_id`; call `POST /v1/chat/completions` (or `/api/chat`) with `ctxo_` API key; reply in-thread with answer + citation links. Reuse Gatekeeper → Retrieve → Synthesis; no new agent graph. |
| TRIG-2 | **Teams ↔ tenant/project binding UX** | P3 | `backlog` | Curator maps Teams team/channel (or installed app) to a Contexto project; fail closed if unbound. Do not trust Teams payload alone for tenant identity. |
| TRIG-3 | **Slack ask bot** (parity with TRIG-1) | P3 | `backlog` | Same thin-adapter pattern after Slack ingest quality is solid; optional; do not block Teams if demand is M365-first. |

### Acceptance criteria (when picked up)

- Engineer can `@mention` / DM Contexto in Teams and get a cited RAG answer for the bound tenant/project.
- Auth uses Contexto API keys (or equivalent service credential); tenant isolation remains enforced server-side.
- Citations link back to original sources (including ingested `teams_thread` where relevant).
- Modes (`triage` / `root_cause` / `fix_plan` / incident commander) are optional request params — same contracts as API/CLI.

### Explicitly out of scope

- Replacing Teams as the collaboration system of record.
- Private chat crawl / org-wide message subscriptions as part of the bot (ingest stays on M365-4 channel threads).
- Unbounded tool-calling agent loops that bypass Retrieve or tenant filters.
- Building a full Teams workflow / ticket / wiki product inside Contexto.

### Suggested implementation shape

1. Azure Bot Service + Teams app manifest (or Graph messaging extension).
2. Adapter service (could live under `backend/app/api/` or a small sidecar) that translates Bot Framework activities → Contexto chat request.
3. Binding table: Teams `team_id`/`channel_id` (and optionally installer) → Contexto `tenant_id`/`project_id` + API key reference.
4. Reply Adaptive Card or markdown with answer snippet + citation URLs.
5. Tests: unbound team → 403/clarification; bound team → mocked `/v1/chat/completions` round-trip; no live Graph/Bot creds in CI.

**Depends on:** stable OpenAI-compat + API-key auth (done); M365 Teams ingest optional but valuable for citations from channel memory.

**Related:** [`docs/M365_INCREMENTAL_SYNC_SPEC.md`](./M365_INCREMENTAL_SYNC_SPEC.md) (ingest vs ask), ADR-0001, ADR-0003.

---

## 16. Frontend chat performance (FP\*)

> Extends **B9** (rAF batching / pinned scroll / memoized markdown). Goal: ChatGPT-class streaming responsiveness with bounded DOM, no full-tree token commits, and measurable CI budgets.

| ID | Item | Priority | Status | Acceptance criteria |
|----|------|----------|--------|---------------------|
| FP1 | Perf budget + instrumentation | P1 | ✅ `done` | Marks for send/first-token/paint/done; `performance-budgets.json`; lab gates documented |
| FP2 | Isolated stream store + metadata batching | P1 | ✅ `done` | Main/thread Zustand stores; tokens+citations+steps coalesce ≤1 commit/frame; composer/transcript isolated |
| FP3 | Incremental markdown + coalesced scroll | P1 | ✅ `done` | Completed blocks immutable; normalize at done only; rAF `scrollTop`; no smooth scroll while streaming |
| FP4 | Cursor pagination + virtualized transcript | P1 | ✅ `done` | `GET /api/sessions/{id}/messages`; ≤80 mounted rows (window + content-visibility); optimistic append from `done` IDs |
| FP5 | Dashboard bootstrap cache + dynamic imports | P2 | ✅ `done` | One tenants/projects/models fetch; persist tenant/project; lazy ThreadPanel/traces/modals |
| FP6 | Production Next + CI budget gates | P1 | ✅ `done` | Multi-stage `next build`/`start` Docker; bundle gzip budget in CI; Playwright mock-SSE suite |
| FP7 | Lab target verification | P1 | ✅ `done` | Unit/CI budgets green (dashboard JS 174.2 KB gzip); Playwright browsers blocked in this env — suite present |

**2026-08-14 hot-path implementation:** `use-chat-stream.ts` now routes main/thread SSE updates through independent Zustand stores and one rAF delta scheduler, marks send/first-byte/first-token/done/cancel, and applies persisted `done` IDs/timestamps without a session refresh. The session store loads cursor-paginated messages and merges done summaries; live rendering uses incremental markdown, pinned scrolling, isolated stream selectors, collapsed historical citations, and lazy thread/trace panels. `npm test` passes; `tsc` remains blocked only by pre-existing Teams/OneNote connector test fixtures.

**Lab budgets:** first-token→paint p95 `<50ms`; stream commit p95 `<8ms` / max `16ms`; composer interaction `<100ms`; no long task `>50ms`; 20–30 flush FPS; ≤80 mounted rows; dashboard JS `<200KB` gzip; CLS `<0.05`.

---

## 17. Future: reviewed resolution capture

> **Status:** backlog only — not scheduled. Evolves the existing **Resolve & Save to Memory** MVP into a production-grade capture flow without turning Contexto into a wiki or system of record.

### Product framing

Contexto should remember confirmed incident resolutions, not automatically learn from every conversation. When an engineer resolves a scoped chat, Contexto should prepare a structured draft, require human review, then persist one canonical tenant/project-scoped resolution record and its retrieval projection. Jira, Azure DevOps, Confluence, and SharePoint remain the authoritative workflow and publishing systems.

Today, resolving a scoped chat summarizes its transcript and indexes one `resolved_chat` vector. The UI reports **In Memory** after a successful vector upsert. The current flow has no editable preview, canonical structured record, lifecycle controls, or destination selection for generic chat.

### Backlog

| ID | Item | Priority | Status | Notes |
|----|------|----------|--------|-------|
| MEM-1 | **Reviewed structured resolution capture** | P1 | ✅ `done` | Draft modal + `POST /api/incident-memory/sessions/{id}/draft`. Nothing indexed until approve. |
| MEM-2 | **Canonical resolution lifecycle + vector projection** | P1 | ✅ `done` | Approve writes one `IncidentResolution` + `resolved_incident`; idempotent on `session_id`; PATCH resolve no longer auto-indexes. |
| MEM-3 | **Destination selection and optional SoR write-back** | P2 | `backlog` | Scoped chats default to their tenant/project. Generic chats require an authorized destination tenant/project before capture. Optionally publish the approved summary to Jira/ADO/Confluence/SharePoint, then retain its external identity and source link. |

### Acceptance criteria (when picked up)

- Nothing is added to retrieval memory until an authorized engineer reviews and approves the draft.
- The approved record preserves tenant/project scope, original session identity, evidence citations, approver, timestamps, and optional external issue identity.
- PostgreSQL is the canonical Contexto record; Qdrant contains a reproducible retrieval projection, and **In Memory** appears only after both writes succeed.
- Repeated approval or retry does not create duplicate memory; external issue identity plus tenant/project is used when available.
- Updating, superseding, or archiving a resolution updates or removes its vector projection without losing audit history.
- Future retrieval labels these records as previous resolutions and cites both the resolution record and original evidence.
- Generic chat capture fails closed until the user selects an authorized destination workspace.
- Tests cover approval, rejection/cancellation, cross-tenant access, invalid destination, partial write failure, retry/idempotency, update, archive, and retrieval isolation.

### Explicitly out of scope

- Automatically treating unfinished or unreviewed chat output as organizational knowledge.
- Building page trees, collaborative document editing, publishing workflows, or other wiki features.
- Replacing Jira/ADO as incident workflow systems or Confluence/SharePoint as authored knowledge systems.
- Storing an unverified LLM summary without evidence provenance and human approval.

### Suggested implementation shape

1. Draft endpoint extracts a typed resolution candidate from the session without indexing it.
2. Review UI allows edits, destination selection, evidence inspection, approval, and cancellation.
3. Approval transaction creates or updates the canonical resolution and an outbox/indexing job.
4. Idempotent worker writes the vector projection and marks the record indexed; failures remain retryable and visible.
5. Optional provider adapter publishes the approved text to the selected system of record and stores its stable external ID/URL.

**Depends on:** existing scoped session persistence, `resolved_chat` ingestion, canonical/versioned indexing, RBAC, and connector write-back permissions.

**Related:** IA1 canonical incident memory, GC1 generic-chat destination constraint, ADR-0001, and [`backend/app/ingestion/chat_ingest.py`](../backend/app/ingestion/chat_ingest.py).

---

## 18. Scheduled Personal Briefings (BRIEF-*)

*Citation-backed Morning Focus / End-of-Day digests for a user’s selected projects. In-app delivery only for MVP. Spec: [`docs/SCHEDULED_BRIEFINGS_SPEC.md`](./SCHEDULED_BRIEFINGS_SPEC.md).*

### Product framing

- Contexto remains memory + retrieval + cited synthesis — not a generic agent builder or notification platform.
- Personal claims require configured external identities and must cite SoR evidence (Jira / GitHub / Slack).
- Empty windows and missing identities produce explicit setup / “no evidence” outcomes — never invented work.

### Backlog

| ID | Item | Priority | Status | Acceptance criteria |
|----|------|----------|--------|---------------------|
| BRIEF-0 | Spec + activity evidence prerequisites (`source_updated_at`, actor metadata, GitHub commits, time/actor retrieval filters) | P1 | ✅ `done` | Spec shipped; connector ingest stores authoritative timestamps/actors; search supports window + actor filters |
| BRIEF-1 | `UserExternalIdentity` + `BriefingDefinition` + `BriefingRun` models and tenant-safe APIs | P1 | ✅ `done` | CRUD + identity upsert; project/timezone validation; 401/403/422 coverage |
| BRIEF-2 | Evidence-window retrieval + Morning/EOD cited synthesis (cite-or-abstain) | P1 | ✅ `done` | Per-project grouped output with citations; empty evidence path |
| BRIEF-3 | Celery Beat dispatcher + manual run (timezone/DST, idempotent windows) | P1 | ✅ `done` | Due definitions enqueue once per window; manual run works |
| BRIEF-4 | Outbound delivery (email / Slack / Teams) | P3 | ⏸ `deferred` | Deferred; in-app history is MVP delivery |

### Explicitly out of scope

- Free-form agent/prompt builder
- Team-wide (non-personal) digests in MVP
- Replacing Jira/GitHub/Slack as systems of record
- Autonomous SoR write-back from briefings

### Changelog

| Date | Note |
|------|------|
| 2026-08-14 | BRIEF-* opened: scheduled personal Morning Focus / EOD briefings (in-app), with activity-evidence prerequisites before generation. Spec: `docs/SCHEDULED_BRIEFINGS_SPEC.md`. |
| 2026-08-14 | BRIEF-0..3 done: activity timestamps/actors + GitHub commits + time/actor retrieval; briefing models/API/identities; Celery Beat + cited Morning/EOD generation; in-app `/dashboard/briefings` UI. BRIEF-4 outbound delivery remains deferred. |

## 19. Connector framework (CF-*)

*Onyx-style connector runtime: connectors yield documents and checkpoints; the framework owns attempts, resume, staged indexing, pruning, scheduling and shared API budgets. Spec: [`docs/CONNECTOR_FRAMEWORK_SPEC.md`](./CONNECTOR_FRAMEWORK_SPEC.md). ADR: [`ADR-0005`](./architecture/ADR-0005-connector-framework.md).*

### Product framing

- Improves ingestion and sync fidelity from systems of record, which is part of the product spine.
- Does not add new sources, permission mirroring or workflow features.

### Backlog

| ID | Item | Priority | Status | Acceptance criteria |
|----|------|----------|--------|---------------------|
| CF-1 | Contract, runner, attempts with checkpoint resume, legacy adapter, native Jira | P1 | `done` | See spec CF-1; notes in [`CONNECTOR_EXTENSION.md`](./CONNECTOR_EXTENSION.md#connector-framework-runtime-cf-1-2026-12-15) |
| CF-2 | Fetch and index split: staged batches, `connector_index` queue, atomic finalize, backpressure | P1 | `done` | Notes in [`CONNECTOR_EXTENSION.md`](./CONNECTOR_EXTENSION.md#connector-framework-index-queue-cf-2-2026-12-15) |
| CF-3 | Scheduler `should_sync`, fences, stop signal, cancel endpoint, connector queues | P1 | `done` | Notes in [`CONNECTOR_EXTENSION.md`](./CONNECTOR_EXTENSION.md#connector-framework-scheduler-and-stop-signal-cf-3-2026-12-15) |
| CF-4 | Pruning task from slim listings with safety guards | P1 | `done` | Notes in [`CONNECTOR_EXTENSION.md`](./CONNECTOR_EXTENSION.md#connector-framework-prune-task-cf-4-2026-12-15) |
| CF-5 | Shared `SourceApiLimiter` per credential; delegated Graph token refresh under lock | P1 | `done` | Notes in [`CONNECTOR_EXTENSION.md`](./CONNECTOR_EXTENSION.md#connector-framework-api-budget-and-graph-tokens-cf-5-2026-12-15) |
| CF-6 | Native Confluence; remaining syncers on the adapter | P2 | `done` | Notes in [`CONNECTOR_EXTENSION.md`](./CONNECTOR_EXTENSION.md#connector-framework-native-confluence-and-jira-enhanced-search-cf-6-2026-12-15) |

### Changelog

| Date | Note |
|------|------|
| 2026-12-15 | CF-* opened after reviewing Onyx `backend/onyx/connectors` and `backend/onyx/background`. ADR-0005 and spec added. |
| 2026-12-15 | CF-6 done: `native/confluence.py` (CQL pages with `_links.next` checkpoints, slim page-ID listing, moved and trashed pages pruned), `native/atlassian.py` shared with Jira, Jira on `/rest/api/3/search/jql`, legacy Confluence syncer reduced to a webhook stub. Backend 1287 passed, 12 skipped. |
| 2026-12-15 | CF-5 done: `connectors/rate_limit.py` (Redis and in-memory per-credential budget, shared Retry-After pause), `graph/session.py` (`GraphTokenProvider`, `graph_client_for_instance`), native Jira on the limiter, OAuth callback stores `expires_at`. Fixed delegated Graph tokens never refreshing. Backend 1270 passed, 12 skipped. |
| 2026-12-15 | CF-4 done: Beat `check_for_pruning` (300s) and `prune_connector_instance` on `connector_prune`; `run_prune` holds the instance lock as a `prune` sync log and records skips; index workers no longer prune. Backend 1237 passed, 12 skipped. |
| 2026-12-15 | CF-3 done: `framework/scheduler.py` (`should_sync`, jitter, failure backoff, fenced dispatch), `framework/coordination.py` (Redis and in-memory lock and fences), Beat `check_for_connector_runs`, stop signal and `POST .../sync/cancel`, five connector queues, frontend stop button and `canceled` status, Alembic 0008. Backend 1213 passed, 12 skipped; frontend 99 passed. |
| 2026-12-15 | CF-2 done: `framework/batches.py` (inline and staged dispatchers, `process_batch`, `abandon_batch`), `framework/finalize.py`, Celery `connector_index` queue and `index_connector_batch`, Alembic 0007. Backend 1172 passed, 12 skipped. |
| 2026-12-15 | CF-1 done: `app/connectors/framework/` (runner, attempts, index, prune, legacy adapter, registry), native Jira, Alembic 0006. Backend 1152 passed, 12 skipped; framework suites 73 passed. |

