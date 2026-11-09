# Project Status

Current branch: `main` (STAB-010 uncommitted; factory notes still dirty and out of this slice)

Current milestone: STAB-010 frontend route protection

Completion percentage: unit-tested

---

## Completed (this slice)

- Anonymous `/dashboard` visits redirect to `/login?next=` when the `contexto_session` cookie is missing.
- `apiFetch` throws `ApiError`. HTTP 401 clears local auth. HTTP 403 does not.
- Sign-out clears the JWT, workspace scope, and the session cookie.
- Login shows FastAPI `detail` as text.
- Spec status: `docs/STABILITY_HARDENING_BACKLOG.md` (STAB-010). Roadmap row: `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`.

---

## Verification (2026-10-20)

**Passed**

- `cd frontend && npm run test` → **80 passed** (29 files), including the STAB-010 auth tests
- `cd frontend && npx tsc --noEmit --pretty false --incremental false` → exit 0
- `curl -sI http://127.0.0.1:3100/dashboard` → `307` `location: /login?next=%2Fdashboard`
- Same request with `Cookie: contexto_session=1` → `200`

**Not run**

- Playwright click-through of a failed login
- Daily instance on `:3000` (that process is not this checkout)

---

## Outstanding tasks

1. Commit STAB-010 when asked.
2. Next P1: STAB-011 chat streaming and session failure visibility. Do not change SSE inside STAB-010.
3. Existing browsers must sign in once so the session cookie is written.
4. Daily `RAG_CONTEXT_GRAPH_ENABLED` stays off until a fresh `--live-neo4j` A/B.
5. MEM-3 SoR write-back remains P2 backlog.

---

## Important decisions

- The session cookie is a presence flag (`contexto_session=1`), not a copy of the JWT. The API still requires the bearer token.
- 401 clears local auth. 403 is a permission error and keeps the session.
- `next` after login is limited to paths that start with `/dashboard`.

---

## Important files

- `frontend/src/lib/api-client.ts`
- `frontend/src/lib/api-error.ts`
- `frontend/src/lib/auth.ts`
- `frontend/middleware.ts`
- `frontend/src/app/dashboard/layout.tsx`
- `frontend/src/app/login/page.tsx`

---

## Database changes

- None

---

## Next recommended prompt

Implement STAB-011 only: make unknown SSE events, JSON-wrapped thread answers, and upload/session failures visible. Do not change route protection, CI, connectors, or `RAG_CONTEXT_GRAPH_ENABLED`.
