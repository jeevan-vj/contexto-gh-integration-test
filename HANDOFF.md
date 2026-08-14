# Project Status

Current branch: `main` (local dirty tree)

Current milestone: BRIEF-\* Scheduled Personal Briefings (in-app MVP)

Completion percentage: BRIEF-0..3 done; BRIEF-4 deferred

---

## Completed (this slice)

- **BRIEF-0..3 (2026-08-14):** Citation-backed personal Morning Focus / End-of-Day briefings.
  - Spec: [`docs/SCHEDULED_BRIEFINGS_SPEC.md`](docs/SCHEDULED_BRIEFINGS_SPEC.md)
  - Activity evidence: authoritative `source_updated_at` + actor fields; GitHub commits; Slack thread IDs/permalinks; `scroll_activity_chunks`
  - Models/API: `UserExternalIdentity`, `BriefingDefinition`, `BriefingRun`; Alembic `0004`
  - Scheduler: Celery Beat `dispatch_due_briefings` (60s) + manual run
  - UI: `/dashboard/briefings` with identities, schedule, run history + citations

---

## Verification (2026-08-14)

**Passed**

- `pytest tests/test_connector_activity_metadata.py tests/test_briefing_evidence.py tests/test_briefing_api.py tests/test_briefing_scheduler.py tests/test_briefing_runner.py` → 24 passed
- `cd frontend && npm test -- --run src/app/dashboard/briefings/page.test.ts src/lib/api-client.briefings.test.ts` → 5 passed

**Not run / blocked**

- Playwright briefings e2e (requires live backend + Chromium; prior env blocked browser download)
- Full backend/frontend suites
- Live Celery Beat smoke against Redis

---

## Important decisions

- Personal briefings only (not team digests); in-app delivery only for MVP.
- Cite-or-abstain; missing identities produce an explicit setup message.
- Do not expand public agent-mode union — briefing synthesis uses a dedicated runner with evidence scroll + LLM.
- Outbound email/Slack/Teams push deferred as BRIEF-4 / TRIG-* adapters.

---

## Outstanding tasks

1. BRIEF-4 outbound delivery when needed.
2. Re-sync connectors so historical chunks pick up timestamps/actors.
3. Live Beat smoke + Playwright briefings flow once browsers available.

---

## Important files

- `backend/app/api/briefings.py`
- `backend/app/briefings/{schedule,runner}.py`
- `backend/app/background/tasks/briefing.py`
- `backend/app/vectordb/search.py`
- `backend/app/connectors/syncers/{base,jira,github,slack}.py`
- `frontend/src/app/dashboard/briefings/page.tsx`
- `docs/SCHEDULED_BRIEFINGS_SPEC.md`

---

## Database changes

- Alembic `0004_briefing_tables` + `init_db` `_ensure_briefing_tables()`
- Tables: `user_external_identities`, `briefing_definitions`, `briefing_runs`

---

## APIs changed

- New `/api/briefings*` routes (see `AGENTS.md`)

---

## Next recommended prompt

Continue from BRIEF MVP: run a live Celery Beat smoke for `dispatch_due_briefings`, re-sync a GitHub/Jira/Slack connector to backfill activity metadata, then execute the Playwright briefings create→run→citations flow against a running stack. Optionally start BRIEF-4 email delivery as a thin adapter over `BriefingRun.output`.
