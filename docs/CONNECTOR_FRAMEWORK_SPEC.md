# Connector framework spec (CF-1 to CF-6)

This spec moves connector sync onto an Onyx-style framework: connectors yield documents and checkpoints, and the framework owns attempts, resume, batching, indexing, pruning, scheduling and shared API budgets. Decision record: [ADR-0005](architecture/ADR-0005-connector-framework.md).

## User story

As an operator connecting large Jira, Confluence, GitHub or Microsoft 365 sources for several customers, I need syncs that resume after a crash, keep indexing when one item fails, avoid duplicate runs, respect shared provider rate limits, and remove deleted items without re-downloading content. Retrieval then reflects the systems of record without manual re-syncs.

## Terms

- **Attempt**: one `sync_logs` row for one run of one connector instance.
- **Window**: `[window_start, window_end]` of provider update times an attempt covers. `window_start` is null on the first run.
- **Checkpoint**: connector-owned JSON (subclass of `ConnectorCheckpoint`, field `has_more`) saved after every batch.
- **Entity failure**: a failure for a scope such as one Jira project or one repo. **Document failure**: a failure for one `source_name`.
- **Slim listing**: stable `source_name` values for every item that still exists, without content.

## Contract

```python
class ConnectorDocument(BaseModel):
    source_name: str            # stable, ID-based; ledger key
    source_type: str
    text: str
    source_url: str = ""
    updated_at: datetime | None = None
    metadata: dict[str, Any] = {}
    ledger: bool = True         # hash-skip and prune tracking in connector_sync_items
    seen_at: datetime | None = None

class ConnectorFailure(BaseModel):
    message: str
    source_name: str | None = None   # document failure
    entity_id: str | None = None     # entity failure

class CheckpointDone:               # last item of every load_from_checkpoint call
    checkpoint: ConnectorCheckpoint

class CheckpointedConnector(ABC, Generic[CT]):
    checkpoint_model: ClassVar[type[ConnectorCheckpoint]]
    def load_from_checkpoint(self, start, end, checkpoint: CT) -> AsyncIterator[Item]: ...

class SlimConnector(ABC):
    slim_source_types: ClassVar[frozenset[str]]
    def list_slim_documents(self) -> AsyncIterator[list[SlimDocument]]: ...
```

`ConnectorRunner` batches documents, passes failures through, flushes pending documents before the checkpoint, and raises if a call ends without exactly one final `CheckpointDone`.

## Data model

| Table | Change | Slice |
|---|---|---|
| `sync_logs` | Add `window_start`, `window_end`, `config_hash`, `checkpoint_json`, `pending_cursor_json`, `docs_fetched`, `failure_count`, `batches_queued`, `batches_done`, `fetch_completed_at` | CF-1 |
| `connector_sync_errors` | New: `sync_log_id`, `connector_instance_id`, `tenant_id`, `source_name`, `entity_id`, `message`, `resolved_at`, `created_at` | CF-1 |
| `connector_instances` | Add `refresh_freq_seconds`, `prune_freq_seconds`, `last_pruned_at` | CF-1 |
| `connector_doc_batches` | New: `sync_log_id`, `connector_instance_id`, `tenant_id`, `batch_num`, `payload_json`, `created_at`; unique `(sync_log_id, batch_num)` | CF-2 |

Alembic: `0006_connector_framework`, `0007_connector_doc_batches`. `init_db()` backfills the same columns for existing local databases.

## API changes

- `POST /api/connectors/instances/{id}/sync` keeps its 202-style body, 404, 403 and 409 behavior.
- New `POST /api/connectors/instances/{id}/sync/cancel` (curator or admin): sets the stop signal for the running attempt. Returns `{"status": "cancel_requested", "sync_log_id": n}`, 404 for unknown instances, 403 without write access, 409 when nothing is running.
- `SyncLog.status` gains `canceled`. Existing values stay: `running`, `completed`, `completed_with_errors`, `failed`.
- `GET /status` and `GET /logs` keep their response shapes. `items_synced` counts indexed documents.

## Slices and acceptance criteria

### CF-1: contract, runner, attempts, legacy adapter, native Jira

- Runner yields document batches of `batch_size`, passes failures through, emits the checkpoint after the batch it covers, and raises when a connector yields no checkpoint or yields items after it.
- Starting an attempt records `window_start` (last successful `window_end` minus a 10-minute overlap, or null), `window_end` and `config_hash`.
- A failed or canceled attempt with a saved checkpoint and the same config hash is resumed with its window and checkpoint. A changed config starts fresh. Three failed attempts in a row with zero fetched documents start fresh.
- The checkpoint is saved after every batch; a crash mid-run resumes at the saved checkpoint.
- Index stage: one ledger query per batch; unchanged hashes are skipped and touched; changed documents are ingested with tenant and project from the instance row; ledger hashes are written only after ingest succeeds.
- Failure threshold: more than 3 failures and more than 10% of documents seen marks the attempt failed.
- Pending cursors apply only when the attempt completes (`completed` or `completed_with_errors`).
- Legacy adapter: every non-native syncer runs through the framework; ledger rows are touched at fetch time; cursor writes are staged; `SyncResult.errors` become failure rows; GitHub runs one checkpoint per repo inside one attempt.
- Native Jira: per-project cursors (EKR-004), page-level checkpoint, comment fetch failure becomes a document failure, 404 project becomes an entity failure that keeps the project's cursor, 401/403 fail the attempt as permanent. Slim listing of issue keys per project. Pruning runs at finalize when due.
- The manual sync endpoint and the scheduled task both go through the framework.

### CF-2: separate fetch from indexing

- With Celery on, each batch is stored in `connector_doc_batches` and indexed by `index_connector_batch` on `connector_index`.
- Counters increment atomically; exactly one worker finalizes an attempt.
- The index task rereads the instance, rejects batches whose `tenant_id` differs from the instance, and deletes the batch row after success.
- Backpressure: fetch pauses while an attempt has more than `CONNECTOR_MAX_PENDING_BATCHES` unprocessed batches.
- Index task retries transient errors; exhausting retries marks the attempt failed without advancing cursors.
- Status: `done` (2026-12-15). Fetch also fails, resumably, after `CONNECTOR_BATCH_STALL_SECONDS` with no index progress (see `CONNECTOR_EXTENSION.md` CF-2 section).

### CF-3: scheduler, fences, stop signal, queues

- `should_sync()` returns false for non-active instances and running attempts, true for instances never synced, and otherwise waits `refresh_freq_seconds` (default `SYNC_INTERVAL_HOURS`) plus deterministic jitter (up to 10%). After failures it retries at `min(300 * 2^(n-1), refresh)` seconds.
- `check_for_connector_runs` runs every 60 seconds under a Redis lock, dispatches at most `CONNECTOR_MAX_DISPATCH_PER_TICK` instances ordered by oldest `last_sync_at`, and sets a fence per instance so a queued instance is not queued twice.
- The fetch loop checks the stop signal and the instance status before every batch. A stop marks the attempt `canceled` and keeps its checkpoint.
- Queues `connector_fetch`, `connector_index`, `connector_webhook` and `connector_prune` exist; webhooks route to `connector_webhook`; workers without `-Q` consume all queues.
- Status: `done` (2026-12-15). The stop signal is `sync_logs.cancel_requested_at` (Alembic 0008), so it works without Redis. A repeated cancel 5 minutes after the first cancels directly. Webhook runs are not cancelable (see `CONNECTOR_EXTENSION.md` CF-3 section).

### CF-4: pruning task

- `check_for_pruning` (Beat) dispatches `prune_connector_instance` on `connector_prune` when `prune_freq_seconds` (default `CONNECTOR_FULL_RECONCILE_INTERVAL_HOURS`) has elapsed since `last_pruned_at`, never while a sync attempt runs.
- Pruning deletes chunks and ledger rows only for `slim_source_types` not returned by the listing.
- An empty listing with a non-empty ledger, or any failed scope listing, deletes nothing and records why.
- Scopes removed from config are pruned only after every configured scope listed successfully.
- Status: `done` (2026-12-15). Prune runs hold the instance lock as `sync_logs` rows of type `prune`, record skips on that row, and retry after `PRUNE_RETRY_AFTER` (1 hour). With Celery off, the inline attempt still prunes after finalize (see `CONNECTOR_EXTENSION.md` CF-4 section).

### CF-5: shared API budget and credentials

- `SourceApiLimiter.acquire(api)` blocks until the per-second budget allows the call. `report_retry_after(api, seconds)` pauses every caller sharing the credential key.
- Graph requests acquire before each call and report `Retry-After`; the budget key is the Graph app (`tenant_id:client_id`).
- Native Jira acquires before each call on key `jira:{base_url}`.
- Delegated Graph tokens: OAuth callback stores `expires_at`; an expired or unknown-age token refreshes under a per-instance lock; a second caller inside the lock reuses the refreshed token; the rotated refresh token is persisted encrypted.
- Status: `done` (2026-12-15). Budgets: `CONNECTOR_GRAPH_REQUESTS_PER_SECOND` (8), `CONNECTOR_JIRA_REQUESTS_PER_SECOND` (10), 0 = unlimited. The token provider runs before every Graph request, so app tokens also renew during long syncs (see `CONNECTOR_EXTENSION.md` CF-5 section).

### CF-6: port remaining connectors

- Confluence moves to a native connector with the same guarantees as Jira, including a slim listing of page IDs per space.
- Every other syncer keeps running through the legacy adapter with staged indexing and checkpoints per unit where available.
- Status: `done` (2026-12-15). Native `ConfluenceConnector` with page-ID slim listing (moved and trashed pages count as missing); Jira on `POST /rest/api/3/search/jql` with `nextPageToken`. GitHub, Slack, Azure DevOps, SharePoint, Teams and OneNote stay on the adapter (see `CONNECTOR_EXTENSION.md` CF-6 section).

## Edge cases and failure modes

- **Tenant isolation**: batch payloads hold no tenant or project. The index stage and prune task read them from the instance row and verify `connector_doc_batches.tenant_id` matches.
- **Instance deleted mid-run**: cascades remove attempts, batches and errors; queued index tasks find no batch and exit.
- **Instance paused mid-run**: fetch stops at the next batch; the attempt is `canceled`.
- **Config changed mid-run**: the next attempt sees a different hash and starts fresh.
- **Auth failure**: 401/403 or `invalid_grant` marks the attempt failed and the instance `error` (existing STAB-008 behavior).
- **Provider throttling**: shared pause per credential; repeated 429 still fails the request after retries, and the attempt resumes from its checkpoint.
- **Redis down with Celery off**: in-process coordination and limiter.

## Out of scope

- Document-level permission sync and source access lists.
- Hierarchy nodes and two-stage conversion.
- Gmail and Google Workspace connectors.
- GitHub App installation tokens.
- Frontend changes beyond the `canceled` status and a stop button.
