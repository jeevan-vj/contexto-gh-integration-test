# ADR-0005: Onyx-style connector framework (checkpointed fetch, staged indexing, pruning)

Status

Accepted

Date

2026-12-15

## Context

Contexto syncs Jira, Confluence, GitHub, Azure DevOps, Slack, SharePoint, Teams and OneNote through `BaseSyncer` subclasses. Each `sync()` call fetches from the provider, embeds through `_ingest_text`, writes the delta ledger, saves cursors and reconciles deletes in one async call per connector instance.

That shape stops scaling once a tenant connects large sources or many tenants share workers:

- A crash restarts the whole instance or scope. `connector_checkpoints` and `CheckpointState` exist but nothing reads or writes them.
- Embedding runs inside the provider fetch loop, so fetch and embedding throughput cannot scale apart.
- Celery Beat enqueues every active instance at the same moment on the default queue. Webhook syncs wait behind full syncs.
- GitHub fans out one Celery task per repo, but every repo task takes the same instance lock, so overlapping repo tasks are skipped with `SyncConflictError`.
- Rate limits are handled inside one process. Workers that share a Microsoft Graph app ignore each other's throttling.
- Delegated Graph tokens are reused after expiry because the OAuth callback stores no expiry.

Onyx (`onyx-dot-app/onyx`, `backend/onyx/connectors` and `backend/onyx/background`) solves the same problems with a connector contract that only yields documents, failures and checkpoints, while the framework owns attempts, checkpoints, batching, queues, pruning and shared API budgets.

## Problem

Sync fidelity from systems of record is part of the product spine (ADR-0001). The current syncer shape cannot resume, cannot isolate failures per item, cannot scale fetching apart from embedding, and has a confirmed GitHub fan-out bug.

## Decision

1. **Connector contract.** Add `app/connectors/framework/`. A native connector implements `CheckpointedConnector.load_from_checkpoint(start, end, checkpoint)`, an async iterator that yields `ConnectorDocument` and `ConnectorFailure` items and ends with exactly one `CheckpointDone`. Async generators cannot return values, so the checkpoint is the last yield. Connectors never touch the database, the vector index or Celery.
2. **Attempts reuse `sync_logs`.** A `SyncLog` row is the attempt record. New columns hold the window, config hash, checkpoint, pending cursor and batch counters. `GET /status`, `GET /logs` and the 409 conflict contract keep working unchanged.
3. **Resume rule (from Onyx).** A new attempt resumes the checkpoint of the previous attempt only when that attempt failed or was canceled, ran with the same config hash, and saved a checkpoint. It also keeps the previous window end. After three failed attempts in a row with no fetched documents, it starts fresh.
4. **Cursors advance only on success.** Connectors and legacy syncers stage cursor updates on the attempt (`pending_cursor_json`). Finalization writes them to `connector_instances.sync_cursor` only when the attempt completes.
5. **Indexing is a separate stage.** The fetch loop batches documents (default 50). Each batch is either indexed inline (`USE_CELERY=false`, tests) or stored in `connector_doc_batches` and indexed by a `connector_index` Celery task. The index stage takes tenant and project from the `connector_instances` row, never from the batch payload. It does one ledger query per batch for hash skipping.
6. **Finalization is atomic.** A conditional `UPDATE sync_logs ... WHERE status='running' AND fetch_completed_at IS NOT NULL AND batches_done >= batches_queued` decides which worker finalizes. Counters use SQL increments.
7. **Failure threshold (from Onyx).** A native attempt aborts when it has more than 3 failures and failures exceed 10% of documents seen. Entity failures (one Jira project, one repo) are recorded in `connector_sync_errors` and do not advance that entity's cursor.
8. **Pruning uses ID-only listings.** A `SlimConnector` lists stable `source_name` values without content. Pruning deletes ledger rows (and their chunks) for the listed source types that the listing did not return. It refuses to delete when the listing is empty but the ledger is not, or when any scope listing failed.
9. **Scheduling.** A Beat task (`check_for_connector_runs`, every 60s, under a Redis lock) applies `should_sync()`: active status, per-instance `refresh_freq_seconds`, deterministic jitter, exponential backoff after failures, and a per-instance Redis fence against double enqueue. Pruning has its own `prune_freq_seconds` and fence.
10. **Queues.** `celery` (default), `connector_fetch`, `connector_index`, `connector_webhook`, `connector_prune`. `celery_app.task_queues` lists all of them so existing workers started without `-Q` consume every queue. Operators can run dedicated pools with `-Q`.
11. **Shared API budget.** `SourceApiLimiter` is keyed by provider and credential. Redis backs it when Celery is on; an in-process limiter backs it otherwise. A `Retry-After` pauses every worker that shares the credential.
12. **Credentials.** Delegated Graph tokens store `expires_at`. Refresh runs under a per-instance lock, rereads the stored tokens, and persists the rotated refresh token encrypted.
13. **Migration path.** `LegacySyncerConnector` wraps any `BaseSyncer`. It intercepts `_ingest_text` and `_ingest_if_changed` to emit documents into the pipeline, touches ledger rows at fetch time so legacy delete reconciliation stays correct, and stages cursor writes. Syncers that expose `checkpoint_units()` (GitHub repos) get one checkpoint per unit. Connectors move to native implementations one at a time.

## Alternatives Considered

1. **Keep `BaseSyncer` and add Celery queues only.** Rejected: no resume, no per-item failures, embedding still blocks fetching.
2. **Adopt Airbyte or Nango as the sync runtime.** Rejected for now: another runtime to operate, and identity, ledger and tenant scoping would move outside Contexto. Revisit if connector count grows past what the team maintains.
3. **Separate `connector_attempts` table.** Rejected: duplicates `sync_logs`, breaks `/status` and `/logs` contracts, and doubles the lock logic.
4. **Store staged batches in Redis.** Rejected: batches must survive a Redis restart, and Postgres already holds the ledger in the same transaction scope.
5. **Copy Onyx hierarchy nodes, conversion stage and document permission sync.** Rejected: Contexto's isolation boundary is tenant and project. Mirroring source access lists needs its own ADR.

## Trade-offs

Advantages

- Crash-safe resume per page or per unit, scoped by window and config hash.
- Fetch and index scale independently; webhooks no longer wait behind backfills.
- Per-item failures stop a single bad document from failing a whole scope.
- Deletes come from cheap ID listings with explicit safety guards.
- Shared rate limits per credential across workers.

Disadvantages

- More moving parts: staged batches, counters, fences and five queues.
- GitHub repos now run sequentially within one attempt instead of in parallel Celery tasks. Parallel repo tasks never worked under the instance lock.
- Legacy syncers still fetch item by item until ported.

## Consequences

- New connectors implement the framework contract, not `BaseSyncer.sync()`.
- `source_name` stability is now load-bearing for pruning as well as dedup.
- Index stage owns ledger hash writes for framework runs. A ledger hash is written only after the content is indexed.
- Operators should run a dedicated `connector_fetch` worker pool in production. A single default worker still works.
- Document permission sync, hierarchy nodes and Gmail/Workspace remain out of scope until a later ADR.

## Related Files

- `backend/app/connectors/framework/` (contract, runner, attempts, fetch, index, prune, scheduler, coordination, limiter, legacy adapter)
- `backend/app/connectors/native/` (native connectors)
- `backend/app/background/tasks/connector_sync.py`
- `backend/app/celery_app.py`, `backend/app/background/celery_beat.py`
- `backend/app/models/db.py`, `backend/alembic/versions/0006_connector_framework.py`, `0007_connector_doc_batches.py`

## References

- Spec: [`docs/CONNECTOR_FRAMEWORK_SPEC.md`](../CONNECTOR_FRAMEWORK_SPEC.md)
- Roadmap: `CF-1` to `CF-6` in [`docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`](../RAG_AND_JAN_IMPROVEMENT_ROADMAP.md)
- Connector guide: [`docs/CONNECTOR_EXTENSION.md`](../CONNECTOR_EXTENSION.md)
- Onyx sources: `connectors/interfaces.py`, `connectors/connector_runner.py`, `background/indexing/run_docfetching.py`, `background/indexing/checkpointing_utils.py`, `background/celery/tasks/docprocessing/utils.py`, `background/celery/tasks/pruning/tasks.py`, `configs/constants.py`
