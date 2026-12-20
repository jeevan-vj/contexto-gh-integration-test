# ADR-0007: Task-scoped automatic conversation memory

Status

Accepted

Date

2026-12-19

## Context

Within one chat session the model only sees the last few turns of history (`_format_chat_history` in `backend/app/agents/synthesis.py`) plus a follow-up query rewrite (`_expand_query_with_context` in `backend/app/agents/retrieval.py`). Nothing carries forward across sessions. If a user worked a problem yesterday and opens a new session today, that prior reasoning is gone.

The only cross-session recall today is human-approved incident memory: `approve_session_resolution` writes a `resolved_incident` chunk to Qdrant (`backend/app/api/incident_memory.py`), which the normal `retrieve` node then finds in later sessions. That path is deliberate and curated, governed by the AGENTS.md invariant "Drafts never write Qdrant. Marking a session resolved indexes nothing."

Users asked for softer continuity: when I keep chatting about the same piece of work, bring back what we already said, without me approving each session. That is a different trust level from curated incident memory, and it needs its own boundary.

## Problem

Contexto has no concept of a unit of work smaller than a project, and no automatic way to recall earlier conversations about that work. Adding automatic cross-session recall touches two invariants at once: memory was human-gated, and retrieval is tenant and project scoped. An uncontrolled version would leak one task's chat into unrelated conversations and let unverified chat outrank curated resolutions.

## Decision

1. **Task as a first-class scope.** New `Task` model (`tenant_id` NOT NULL, `project_id`, `title`, `status`, `created_by_user_id`). `ChatSession` gains a nullable `task_id`. The scope hierarchy becomes tenant to project to task to session. A session with no task behaves exactly as before.

2. **Automatic conversation memory, not approval-gated.** When a turn reaches `completed` in a task-scoped session (`finalize_turn` in `backend/app/api/chat_persistence.py`), the session is summarized and written to Qdrant as one chunk with `source_type="conversation_memory"`, keyed by `task_id`. One chunk per session, rewritten on each completed turn, so volume tracks session count, not message count. Streaming, interrupted, and failed turns write nothing. Generic (`all_authorized`) and untasked sessions write nothing.

3. **Strict task scoping on recall.** `conversation_memory` chunks are excluded from the normal project-wide query (`exclude_source_types` in `backend/app/vectordb/search.py`) so they never leak across tasks in the same project. The `retrieve` node pulls them only through a dedicated query filtered by `task_id` (`search_chunks(task_id=...)`), and only when the active session has a `task_id`.

4. **Team-shared within tenant and project.** Recall is not filtered by user. Any member authorized on the tenant and project sees the task's conversation memory. Tenant and project isolation still holds through the existing filter; task memory never crosses a tenant or project boundary.

5. **Curated memory stays authoritative.** In `_boost_resolved_incident_chunks` (`backend/app/agents/retrieval.py`), `conversation_memory` gets a smaller boost than `resolved_incident` and is clamped so an approved resolution always outranks an equally similar raw conversation.

6. **Citation parity.** `conversation_memory` joins the `Citation.source_type` literal (`backend/app/models/schemas.py`), the synthesis evidence label map, and the frontend union (`frontend/src/types/index.ts`), enforced by `backend/tests/test_source_type_contract.py`.

## Alternatives Considered

- **Reuse the dormant `resolved_chat` writer and source type.** `vectorize_resolved_chat` already summarizes a resolved chat. Rejected as the primary label because `resolved_chat` carries a manual-resolve meaning in the schema and is mapped to the `previous_resolution` synthesis label. A separate `conversation_memory` type keeps auto memory distinct from both resolve paths and lets retrieval rank it lower.
- **Index every message instead of one summary per session.** Rejected. Message-level volume would grow the Qdrant collection fast and the `test_static_contracts.py` baseline is frozen. One rewritten chunk per session keeps growth bounded.
- **Recall any prior session in the same project (task as a label only).** Rejected per product decision. Project-wide auto recall pulls in unrelated conversations and erodes precision. Strict task scoping is the boundary.
- **Keep it human-gated (approval only).** Rejected because it does not solve the stated need: continuity without a per-session approval step.
- **Scope recall to the current user's own sessions.** Rejected per product decision in favor of team-shared task memory inside the tenant and project.

## Trade-offs

Advantages

- Continuity across sessions on the same task with no approval step.
- A real unit of work (task) under project, usable beyond memory.
- Strict task scoping and the score clamp keep precision and keep curated memory on top.

Disadvantages

- Breaks the former "memory is human-gated" invariant for the `conversation_memory` type. The invariant now reads: automatic memory is allowed only as task-scoped `conversation_memory`, ranked below approved memory; all other Qdrant writes stay human-gated.
- Auto writes grow the Qdrant collection with session count. Retention and deletion are deferred to EKR-017.
- Summarization runs an extra LLM call on each completed task-scoped turn.

## Consequences

- A schema change ships with Alembic `0010` and a `docs/migrations.md` entry, plus an `_ensure_*` backfill in `init_db()` for local databases that skip Alembic.
- Any future change to what auto memory recalls must preserve strict task scoping and the rank clamp, or update this ADR.
- Retention, expiry, and a memory-library view for `conversation_memory` are out of scope here and tracked under EKR-017 and the incident-memory UI items.

## Related Files

- `backend/app/models/db.py` (`Task`, `ChatSession.task_id`, `_ensure_task_tables`)
- `backend/alembic/versions/0010_tasks.py`
- `backend/app/models/schemas.py` (`Citation.source_type`, task schemas)
- `backend/app/api/tasks.py`, `backend/app/api/sessions.py`
- `backend/app/ingestion/chat_ingest.py` (`vectorize_conversation_memory`)
- `backend/app/api/chat_persistence.py` (`finalize_turn` hook)
- `backend/app/vectordb/search.py` (`task_id`, `exclude_source_types`)
- `backend/app/agents/retrieval.py` (task-scoped recall, score clamp)
- `frontend/src/types/index.ts` (`Citation.source_type`)

## References

- EKR-033 in [`ENTERPRISE_KNOWLEDGE_READINESS_BACKLOG.md`](../ENTERPRISE_KNOWLEDGE_READINESS_BACKLOG.md)
- ADR-0001 (system boundary): recall stays tenant and project scoped and citation-first.
- ADR-0006 (chat run lifecycle): only `completed` turns feed memory.
- AGENTS.md "Incident memory" invariants.
