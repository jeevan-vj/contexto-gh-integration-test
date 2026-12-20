# ADR-0006: Chat run decoupled from the HTTP response

Status

Accepted

Date

2026-12-18

## Context

Before this change, `POST /api/chat` ran the graph inside the SSE response. The response generator was the only consumer of the graph's token queue. A reload, a closed laptop lid or a proxy timeout ended the response, which cancelled the graph or left it writing into a queue nobody read. The user lost the answer, the session had no row for it, and Retry had nothing to point at.

The comparison with t3code (backlog: [`CHAT_STREAMING_HARDENING_BACKLOG.md`](../CHAT_STREAMING_HARDENING_BACKLOG.md), STREAM-008) showed the pattern that fixes this: a run has an identity, its events are sequenced and stored, and any client can replay from a cursor.

## Problem

Answer delivery depended on one TCP connection. Contexto needs every turn to end in a known state (`completed`, `interrupted`, `failed`) that later prompts, drafts and incident memory can trust, and a reload must not lose a run that is still producing a cited answer.

## Decision

1. **Run identity.** `POST /api/chat` saves the user row and a `streaming` assistant placeholder with a `run_id` (Alembic `0009`) before the graph starts, and emits `run_started {run_id, user_message_id, assistant_message_id}` first.
2. **One producer, many readers.** The existing frame generator (`_stream_chat_response`) stays the only producer. `app/chat_runs/runner.py` `pump_run` copies its frames into a run event log under a `RunRegistry` task. Every HTTP response, the original POST included, tails that log through `app/chat_runs/stream.py` `tail_run`.
3. **Sequenced frames.** Each stored frame gets a monotonic sequence number, sent as an SSE `id:` line. `GET /api/chat/runs/{run_id}/events?after=N` (or `Last-Event-ID`) replays frames after `N` and tails to the terminal frame.
4. **Event log backends.** `RedisRunEventLog` (Redis stream `chat:run:{id}`, `MAXLEN ~10000`, expiry `CHAT_RUN_LOG_TTL_SECONDS` after the terminal frame) when Celery is on, `InMemoryRunEventLog` otherwise. `CHAT_RUN_LOG_BACKEND` overrides `auto`.
5. **Stop is explicit, disconnect has grace.** Stop calls `POST /api/chat/runs/{id}/cancel`. A closed connection does not cancel: subscribers touch a `:seen` key, and `RunStopSignal` cancels only after `CHAT_DISCONNECT_GRACE_SECONDS` with no subscriber. Both stop paths save the partial answer as `interrupted` with an `interrupt_reason`.
6. **Expired logs fall back to the row.** When the log is gone, the reattach route returns a `snapshot` of the saved row plus its terminal frame. A `streaming` row with no live producer is marked `interrupted` (`server_restart`).
7. **Authorization.** The reattach and cancel routes resolve the run through its assistant row and apply the session's owner, tenant and project checks. Every failure returns 404 so run IDs cannot be probed.
8. **`/v1/chat/completions` is unchanged.** It streams directly with `RequestStopSignal`, because OpenAI clients have no reattach protocol.

## Alternatives Considered

- **Keep the graph inside the response and persist on disconnect.** Saves the partial answer but still cancels a run the user wants, and gives a second tab nothing to attach to.
- **Run chat through Celery.** Gives durability across API restarts, but adds broker latency to the first token and moves the tenant-scoped retrieval path into workers. Rejected for now. The orphan rule in decision 6 covers restarts.
- **WebSockets.** Bidirectional, but needs a new auth path and breaks the SSE contract the CLI and `/v1` clients use.
- **Postgres as the event log.** Durable, but token-rate writes add load and latency. Postgres keeps the canonical row; the log is a short-lived replay buffer.

## Trade-offs

Advantages

- Reload, a second tab, and short network drops continue the same run.
- Every turn ends in a stored terminal status. Only `completed` rows feed history, drafts and memory (`VISIBLE_IN_HISTORY`).
- Stop is a server action, so it works when the client connection is already gone.

Disadvantages

- The in-memory backend only replays within one API process. Multi-process deployments need Redis.
- An API restart loses in-flight runs. They become `server_restart` instead of resuming.
- The route now owns a background task and a separate DB session (`run_db`) whose lifetime outlives the request.

## Consequences

- New stream events must flow through `pump_run` so they get a sequence number. Frames written straight to the response bypass replay.
- `STREAM_END` ownership stays with `_invoke_graph_to_queue` (AGENTS.md "Graph contract").
- Tests must keep `CHAT_RUN_LOG_BACKEND=memory` and a dead `REDIS_URL` (`backend/tests/conftest.py`). The default `REDIS_URL` is the production Redis on 6379.
- The Redis backend has one integration test, `pytest -m redis` with `CONTEXTO_TEST_REDIS_URL` pointing at the dev Redis (6380).

## Related Files

- `backend/app/chat_runs/event_log.py`, `manager.py`, `runner.py`, `stream.py`
- `backend/app/api/chat.py` (`_start_run_response`, `_produce_run`, `_finalize_unfinished_turn`)
- `backend/app/api/chat_runs.py`, `backend/app/api/chat_persistence.py`
- `backend/alembic/versions/0009_chat_message_run_status.py`
- `frontend/src/lib/chat-stream-client.ts` (`streamChatRun`, `SeqCursor`), `frontend/src/hooks/use-chat-stream.ts` (`consumeRun`, `resumeRun`)
- `backend/tests/test_chat_runs.py`

## References

- [`CHAT_STREAMING_HARDENING_BACKLOG.md`](../CHAT_STREAMING_HARDENING_BACKLOG.md) STREAM-003, STREAM-004, STREAM-008
- [`API.md`](../API.md#chat)
- ADR-0001 (system boundary): runs stay tenant-scoped and citation-first.
