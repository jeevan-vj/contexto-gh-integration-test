# Project Status

Current branch: `main` (local dirty tree)

Current milestone: FP\* AI Chat Performance (extends B9)

Completion percentage: FP1–FP7 implemented; lab/CI budgets verified; Playwright browser run blocked in this environment

---

## Completed (this slice)

- **FP1–FP7 (2026-08-14):** ChatGPT-class streaming performance foundations.
  - Scoped stream stores + unified rAF flush: [`frontend/src/stores/chat-stream-store.ts`](frontend/src/stores/chat-stream-store.ts), [`frontend/src/lib/stream-flush-scheduler.ts`](frontend/src/lib/stream-flush-scheduler.ts), [`frontend/src/hooks/use-chat-stream.ts`](frontend/src/hooks/use-chat-stream.ts)
  - Isolated live bubble + windowed transcript: [`live-assistant-bubble.tsx`](frontend/src/components/chat/live-assistant-bubble.tsx), [`chat-transcript.tsx`](frontend/src/components/chat/chat-transcript.tsx)
  - Incremental markdown + pinned scroll: [`incremental-markdown.ts`](frontend/src/lib/incremental-markdown.ts), [`use-pinned-scroll.ts`](frontend/src/hooks/use-pinned-scroll.ts)
  - Persist-before-done + cursor messages API: [`backend/app/api/chat.py`](backend/app/api/chat.py), [`backend/app/api/sessions.py`](backend/app/api/sessions.py), Alembic `0003`
  - Bootstrap cache + production Next/Docker + CI budget gate
  - Perf marks / budgets: [`chat-perf.ts`](frontend/src/lib/chat-perf.ts), [`performance-budgets.json`](frontend/performance-budgets.json)

---

## Verification (2026-08-14)

**Passed**

- `cd frontend && npm run test` → 54 passed
- `cd frontend && npx tsc --noEmit`
- `cd frontend && npm run build`
- `cd frontend && node scripts/check-bundle-budget.mjs` → **174.2 KB gzip / 200 KB**
- `cd backend && pytest tests/test_api_sessions.py tests/test_api_chat.py -q` → 23 passed

**Not run / blocked**

- Playwright `e2e/chat-perf.spec.ts` — Chromium download blocked by corporate proxy/Zscaler
- Full backend `pytest tests/`
- Live React Profiler / Chrome traces on 500-message fixtures
- Field INP p75 (requires production RUM samples)

**Target status**

| Target | Status |
|--------|--------|
| Dashboard JS gzip `<200 KB` | **Passed** (174.2 KB) |
| Transcript mount soft cap ≤80 | **Passed** (unit + window helper) |
| Stream flush coalescing | **Passed** (scheduler unit tests) |
| Persist-before-done + pagination isolation | **Passed** (pytest) |
| First-token→paint / commit / long-task / CLS lab e2e | **Pending** Playwright browsers |
| Field INP p75 `<100 ms` | **Pending** production telemetry |

---

## Important decisions

- TanStack Virtual could not be installed (`npm 403` on `@tanstack/virtual-core`); used estimated-height windowing + `content-visibility` instead.
- SSE `done` is additive and backward compatible; save happens before `done` when `session_id` is set.
- Full-session refresh removed from the send/regenerate/edit hot path; resolve flows may still refresh as needed.
- Production frontend image uses `output: "standalone"` + `node server.js`; keep [`frontend/Dockerfile.dev`](frontend/Dockerfile.dev) for local bind-mounts if present.

---

## Next steps

1. Run `npx playwright install chromium` on an unrestricted network and execute `e2e/chat-perf.spec.ts`.
2. Optional: swap windowing for `@tanstack/react-virtual` once registry access works.
3. Wire field Web Vitals/INP reporting once a production host is available.
4. Operator: `alembic upgrade head` (includes `0003` chat message cursor index).

---

## Key files

- `frontend/src/hooks/use-chat-stream.ts`
- `frontend/src/stores/chat-stream-store.ts`
- `frontend/src/components/chat/chat-interface.tsx`
- `frontend/src/components/chat/chat-transcript.tsx`
- `frontend/src/providers/dashboard-bootstrap-provider.tsx`
- `backend/app/api/chat.py`
- `backend/app/api/sessions.py`
- `backend/alembic/versions/0003_chat_messages_session_cursor_index.py`
- `frontend/Dockerfile`
- `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md` (§16 FP\*)
- `docs/engineering/issues.md` (streaming re-render entry)

---

## Next recommended prompt

> Run Playwright chat-perf on a machine with Chromium available, profile 50/250/500-message streams under 4× CPU throttle, and replace the soft window with `@tanstack/react-virtual` if npm access is restored. Keep FP invariants from HANDOFF.md.
