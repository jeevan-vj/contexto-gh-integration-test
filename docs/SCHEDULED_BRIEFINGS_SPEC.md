# Scheduled Personal Briefings Spec (BRIEF MVP)

## Problem

Engineers jump across customers and projects every day. At start of day they need a grounded focus list; at end of day they need a cited summary of what they completed, progressed, and left unfinished — without rebuilding context from Jira, GitHub, and Slack by hand.

## User Story

As a Contexto user, I want scheduled Morning Focus and End-of-Day briefings for my selected projects so I can see my personal activity with citations, plus evidence-backed next focus items, delivered in-app.

## Scope (MVP)

- Two fixed templates: `morning_focus`, `end_of_day`.
- Personal briefings only (owner’s work across selected projects).
- In-app delivery only (definition list + run history with citations).
- User external identity bindings (Contexto user ↔ Jira/GitHub/Slack actor IDs).
- Timezone-aware Celery Beat scheduling + manual “Run now”.
- Evidence window retrieval with authoritative `source_updated_at` + actor filters.
- Cite-or-abstain synthesis; never invent completed work.

## Out Of Scope (MVP)

- Generic prompt/agent builder or free-form “create an agent”.
- Team / project-wide summaries (not personal).
- Email, Slack, or Teams push delivery (follow-up BRIEF-4).
- Arbitrary cron expressions.
- Autonomous write-back into systems of record.
- Employee directory / who-knows social graph.

## Contracts

### Templates

| Type | Evidence window default | Output contract |
|------|-------------------------|-----------------|
| `morning_focus` | Since previous EOD (or last 16h) | Recent changes, unresolved assigned work, blockers, suggested focus (cited) |
| `end_of_day` | Since previous morning (or last 12h) | Completed, progressed, blocked, unfinished, suggested tomorrow focus (cited) |

### Identity

`UserExternalIdentity`:

- `user_id`, `tenant_id`
- `provider` ∈ `jira` | `github` | `slack`
- `external_actor_id` (Jira accountId / GitHub login / Slack user ID)
- unique `(user_id, tenant_id, provider)`

Missing identity for a provider with selected project connectors → run may still proceed for other providers; claims for unmapped providers are omitted with an explicit setup note.

### Definition

`BriefingDefinition`:

- `owner_user_id`, `tenant_id`
- `name`, `briefing_type`
- `project_ids` (JSON list; all must belong to tenant + user access)
- `schedule_time` (`HH:MM` local), `timezone` (IANA)
- `enabled`, `next_run_at`, `last_evidence_cursor_at`
- timestamps

### Run

`BriefingRun`:

- `briefing_id`, `tenant_id`, `owner_user_id`
- `window_start`, `window_end` (UTC)
- `status` ∈ `queued` | `running` | `completed` | `failed` | `skipped`
- `input_text`, `output_json` (answer + citations + per-project sections)
- `error_message`, `started_at`, `completed_at`
- uniqueness: one run per `(briefing_id, window_start, window_end)`

### API

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/briefings?tenant_id=` | Owner’s definitions for tenant |
| POST | `/api/briefings` | Create definition |
| GET | `/api/briefings/{id}` | Detail |
| PATCH | `/api/briefings/{id}` | Update schedule/projects/enabled |
| DELETE | `/api/briefings/{id}` | Delete |
| POST | `/api/briefings/{id}/run` | Manual run (idempotent for same window) |
| GET | `/api/briefings/{id}/runs` | Run history |
| GET | `/api/briefings/identities?tenant_id=` | List bindings |
| PUT | `/api/briefings/identities` | Upsert bindings |

### Scheduler

- Celery Beat every 60s → `dispatch_due_briefings`.
- Due when `enabled` and `next_run_at <= now(UTC)`.
- Atomically claim by advancing `next_run_at` before enqueue.
- Task `run_briefing(briefing_id, window_start, window_end)` is idempotent.

### Generation

1. Load definition + owner identities.
2. For each selected project, retrieve chunks with tenant/project + time window + actor match filters.
3. Build a structured prompt grouped by project.
4. Synthesize with `suppress_clarification=True`; cite-or-abstain.
5. Persist `output_json` before marking `completed`.

### Activity evidence prerequisites

Connector ingest must pass authoritative:

- `source_updated_at` (top-level Qdrant payload)
- `actor_id` / `actor_login` / `assignee_id` in metadata (and filterable top-level where needed)
- Stable `source_name`
- GitHub commit activity for configured repos
- Slack message `ts` as datetime + real permalink when available

## Security And Tenancy

- JWT required; owner-scoped definitions (users only see/edit their own).
- Enforce tenant membership; every `project_id` must belong to tenant and be accessible.
- Background tasks re-validate ownership and tenant.
- Never invent personal activity; empty window → explicit “no evidence found”.
- Fail closed on cross-tenant access.

## Acceptance Criteria → Test Mapping

1. **Activity timestamps reach Qdrant** — `test_connector_activity_metadata.py`
2. **Time + actor filtered retrieval** — `test_briefing_evidence.py`
3. **Identity CRUD + uniqueness** — `test_briefing_api.py`
4. **Definition CRUD, project validation, timezone 422** — `test_briefing_api.py`
5. **Manual run creates cited BriefingRun** — `test_briefing_runner.py`
6. **Scheduler due/not-due, DST, idempotent dispatch** — `test_briefing_scheduler.py`
7. **Empty evidence / missing identity paths** — `test_briefing_runner.py`
8. **Tenant isolation 403** — `test_briefing_api.py`
9. **Frontend create → run → citations** — `briefings/page.test.ts` + Playwright flow

## Roadmap IDs

| ID | Item |
|----|------|
| BRIEF-0 | Spec + ingest prerequisites |
| BRIEF-1 | Models + API + identities |
| BRIEF-2 | Evidence window retrieval + cited synthesis |
| BRIEF-3 | Celery scheduler + manual run |
| BRIEF-4 | Outbound delivery (deferred) |

## Rollout Notes

- Ship in-app first.
- Re-index/sync connectors after timestamp/actor metadata fix so historical windows work.
- Defer email/Slack/Teams push to BRIEF-4 / TRIG-* adapters.