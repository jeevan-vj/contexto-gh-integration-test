# Project Status

Current branch: `main` (local dirty tree)

Current milestone: GC1 Generic Chat across authorized workspaces

Completion percentage: GC1 implemented and focused-verified

---

## Completed (this slice)

- **GC1 (2026-08-14):** JWT-only Generic Chat (`scope_mode=all_authorized`) searches every tenant the signed-in user can access.
  - Scope resolver: [`backend/app/security/query_scope.py`](backend/app/security/query_scope.py)
  - Chat/session contracts + citations: [`backend/app/models/schemas.py`](backend/app/models/schemas.py)
  - Multi-tenant Qdrant filter + balanced merge: [`backend/app/vectordb/search.py`](backend/app/vectordb/search.py), [`backend/app/agents/retrieval.py`](backend/app/agents/retrieval.py)
  - Persistent generic sessions + migration: [`backend/alembic/versions/0002_chat_session_scope.py`](backend/alembic/versions/0002_chat_session_scope.py)
  - UI: chat scope selector, text-only generic mode, labelled citation cards
  - Tests: [`backend/tests/test_generic_chat.py`](backend/tests/test_generic_chat.py), frontend `chat-request.test.ts`

---

## Verification (2026-08-14)

**Passed**

- `pytest tests/test_generic_chat.py tests/test_api_chat.py tests/test_api_chat_api_key.py -v` (36)
- `pytest tests/test_generic_chat.py tests/test_agents.py::TestRetrievalNode tests/test_agents.py::TestCompiledGraph -v` (21)
- `npm run test -- --run src/lib/chat-request.test.ts` (4)

**Not run**

- Full backend suite
- Full frontend vitest / Playwright e2e
- Live multi-tenant embedding mismatch smoke against real Qdrant indexes

---

## Important decisions

- Effective search scope = server-loaded user memberships only (never client-supplied tenant lists).
- API keys / OpenAI-compat / CLI / MCP remain single-tenant in this slice.
- Attachments and resolve-to-memory are disabled for generic sessions.
- Project isolation is still membership-at-tenant (no `user_projects` ACL yet).

---

## Next steps

1. Optional: OpenAI-compat / CLI / MCP surface for `all_authorized` (new ADR if needed).
2. Optional: project-level ACLs if org policy requires tighter than tenant membership.
3. Operator: run Alembic `0002_chat_session_scope` (or restart backend for `_ensure_chat_session_columns`).

---

## Key files

- `backend/app/security/query_scope.py`
- `backend/app/api/chat.py`
- `backend/app/api/sessions.py`
- `backend/app/vectordb/search.py`
- `backend/app/agents/retrieval.py`
- `backend/app/agents/synthesis.py`
- `frontend/src/hooks/use-tenant-context.ts`
- `frontend/src/components/layout/context-selector.tsx`
- `docs/migrations.md`
- `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md` (GC1)
