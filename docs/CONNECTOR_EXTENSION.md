# Connector extension contract (J6)

Contexto connectors sync external sources into the tenant knowledge base via a small, stable interface. New providers should implement this contract rather than ad-hoc ingest calls.

## Registry entry

Add a `ConnectorDef` in [`backend/app/connectors/registry.py`](../backend/app/connectors/registry.py):

- `id`, `display_name`, `category`, `description`
- OAuth fields (`oauth_authorize_url`, `oauth_token_url`, scopes) when applicable
- `supported_sources`: list of source type strings (must match `Citation.source_type` in schemas)

## Syncer implementation

Create `backend/app/connectors/syncers/<provider>.py` extending [`BaseSyncer`](../backend/app/connectors/syncers/base.py):

| Method | Responsibility |
|--------|----------------|
| `sync()` | Full sync; report progress via `_report_progress()` |
| `sync_incremental(event_type, payload)` | Webhook or poll-driven delta |

Use `_ingest_text()` / `ingest_source_directory()` for content; never bypass tenant/project scoping. `_ingest_text` delegates to shared [`app/ingestion/text.py`](../backend/app/ingestion/text.py) `ingest_text_content` (same path as MCP `ingest_text`).

### Activity metadata invariants (BRIEF-0)

Pass authoritative activity fields through ingest so briefings and recency ranking are correct:

- `source_updated_at` — event time from the provider (Jira `updated`, GitHub `updated_at`/`merged_at`/commit date, Slack message `ts`), not sync wall-clock
- `actor_id` / `actor_login` — who authored or owns the activity
- `assignee_id` / `assignee_login` — when the provider has assignment
- Stable ID-based `source_name` (never title-only)
- Promote actor fields into top-level Qdrant payload (versioned upsert does this) so `search_chunks` / `scroll_activity_chunks` can filter

Register in [`get_syncer()`](../backend/app/connectors/syncers/__init__.py).

## API surface (unchanged for extensions)

- Catalog: `GET /api/connectors/catalog`
- OAuth: provider-specific authorize + shared callback
- Instances: CRUD, `POST .../sync`, `GET .../status`, `GET .../logs`

## Optional plugin load path

For out-of-tree connectors, a future loader may:

1. Read `CONNECTOR_PLUGIN_PATH` (directory of Python packages)
2. Import modules exporting `register(registry: list[ConnectorDef])`
3. Merge defs and syncer factories at startup

Until that ships, in-tree registration in `registry.py` + `get_syncer()` is required.

## Checklist for a new connector

- [ ] `ConnectorDef` + icons/copy in frontend marketplace
- [ ] Syncer with full + incremental paths
- [ ] Fernet-encrypted tokens via existing `ConnectorInstance` model
- [ ] Source types documented in synthesis evidence labels
- [ ] Tests with mocked HTTP (no live OAuth in CI)

---

## 2026-07 connector architecture decision record

This section captures the **current architecture decisions**, the concrete implementation problems encountered, and the solutions chosen so future AI agents can extend connectors without rediscovering failures.

### Scope shipped

- Added non-OAuth connector support for:
  - `azure_devops` (PAT token)
  - `sharepoint` (app credentials from env + Graph token)
- Introduced delta-sync primitives for poll-based diff ingestion:
  - hash-skip unchanged content
  - cursor-based updated-since polling
  - explicit delete reconciliation

### Decision 1: Keep one `ConnectorInstance` model and add a token/api-key create path

**Decision**
- Reuse `ConnectorInstance` for OAuth and non-OAuth connectors.
- Add `POST /api/connectors/instances` for `auth_type in ("token", "api_key")`.
- Keep existing OAuth callback flow unchanged.

**Why**
- Avoid a parallel model/table for PAT connectors.
- Preserve backward compatibility with existing connector UI/API.
- Minimize migration risk in a large, already-dirty branch.

**Implementation**
- API route: `backend/app/api/connectors.py`
- Request schema: `ConnectorInstanceCreate` in `backend/app/models/schemas.py`
- Encryption remains Fernet via `auth_data_encrypted`.

### Decision 2: Use metadata ledger table instead of stable vector IDs

**Decision**
- Keep current Qdrant behavior (random point IDs, delete-before-upsert).
- Add `ConnectorSyncItem` SQL table as sync ledger:
  - `(connector_instance_id, source_name, source_type)` unique
  - `content_hash`, `external_updated_at`, `last_seen_at`

**Why**
- Existing pipeline already assumes delete-by-source semantics.
- Switching to deterministic point IDs would be a riskier cross-cutting change.
- Ledger enables diff detection and safe deletion reconciliation without changing vector schema.

**Implementation**
- Model + backfill: `backend/app/models/db.py`
- Backfill hook: `_ensure_connector_sync_items()`.

### Decision 3: Centralize delta logic in reusable helper + BaseSyncer helpers

**Decision**
- Shared helper module `backend/app/connectors/delta.py`.
- Shared BaseSyncer helpers:
  - `_get_delta_cursor()`, `_save_delta_cursor()`
  - `_ingest_if_changed(...)`
  - `_reconcile_deletes(...)`

**Why**
- Prevent each provider from re-implementing hash/cursor/deletion logic differently.
- Keep provider syncers focused on provider APIs and document rendering only.

### Decision 3a: Separate delta sync from snapshot reconciliation (EKR-004, 2026-11-16)

**Problem**
- Jira and Confluence fetched only items updated since one shared cursor, then called `_reconcile_deletes` on every run. Each incremental sync deleted the vectors and ledger rows of every unchanged issue and page.
- A failed project or space still ran deletion and still advanced the shared cursor, so its items were removed and its later changes were skipped.

**Decision**
- `BaseSyncer._run_scoped_delta_sync(scopes, source_type, scope_label, sync_scope)` drove Jira (projects) and Confluence (spaces). Since CF-1 (Jira) and CF-6 (Confluence) both run as native connectors with the same per-scope cursors (`native/atlassian.py`), deletes come from pruning, and the helper was removed (2026-12-15).
- Each scope has its own cursor in `ConnectorInstance.sync_cursor` (`scope_cursors`). The framework stages it per attempt and applies it only when the attempt completes (ADR-0005). `last_full_snapshot_at` is still carried in the payload but nothing writes it.
- Native Jira and Confluence syncs never delete. A sync touches the ledger row of every item it lists, including unchanged ones.
- Deletes run only in `framework/prune.py` on the `connector_prune` queue. A prune runs when `prune_freq_seconds` or `CONNECTOR_FULL_RECONCILE_INTERVAL_HOURS` (default 24) has elapsed since `last_pruned_at`. It takes a slim listing of every configured scope, skips the run when any scope listing fails or a listing comes back empty while the ledger has rows, keeps items seen after the listing started, and deletes an item only when `confirm_missing()` confirms it is gone. Items of scopes removed from config are pruned only after the remaining scopes list completely. The per-instance `config["full_reconcile_interval_hours"]` key is not read.
- A failed scope keeps its items and its cursor. The next run retries it from its own cursor. A scope added to config has no cursor, so it gets a full listing.
- `_ingest_if_changed` touches the ledger row when the text is empty, so a blank item is not treated as deleted.
- A failed Jira comment fetch is a document failure: the issue is not ingested, the project continues, and its cursor holds at that issue's `updated` so the next run retries it.
- Legacy syncers still call `BaseSyncer._reconcile_deletes`, and only Azure DevOps and OneNote do. Azure DevOps reconciles only on a cursor-less run, only for projects that finished, and only for the source types enabled in `source_types` (a disabled type was never listed). It keeps one cursor for all projects, so it does not save the cursor when any project fails. A wiki page-tree fetch that fails with anything other than `404` fails the project, so its pages are not reconciled. A `404`, or a wiki entry without an `id`, skips wiki reconciliation for that project without failing it, because Azure DevOps can return `404` for permission or branch problems as well as an empty wiki (2026-12-19). OneNote reconciles only the sections it listed.
- Azure DevOps does not reconcile again after its first cursor, so upstream deletions stay indexed until the cursor is reset.

**Rules for new syncers**
- Call `_reconcile_deletes` only after a complete listing of the items it covers. Pass `source_name_prefix` to limit it to that listing.
- Build `source_name` as `f"{scope}/{id}"` for scoped sources, so pruning can match removed scopes by prefix.
- Do not advance a cursor past a scope that failed.

### Decision 4: Polling-only diffs first, webhooks optional later

**Decision**
- Implement scheduled delta polling first.
- Keep `sync_incremental()` as no-op for new non-webhook connectors.

**Why**
- Consistent behavior across Jira/Confluence/ADO/SharePoint.
- Lower operational complexity than introducing 4 webhook protocols immediately.

### Decision 5: Microsoft Graph auth — per-instance credentials with env fallback (ADR-0003, 2026-08-06)

**Decision**
- SharePoint, Teams, and OneNote use encrypted per-instance credentials on `ConnectorInstance` (`auth_data_encrypted` + optional `config.graph_auth`).
- Deployment env vars (`SHAREPOINT_TENANT_ID`, `SHAREPOINT_CLIENT_ID`, `SHAREPOINT_CLIENT_SECRET`) remain a documented compatibility fallback only.
- Teams/OneNote OAuth also uses `SHAREPOINT_CLIENT_ID` / `SHAREPOINT_CLIENT_SECRET` (shared Entra app).
- Connector create/update/delete/sync requires curator/admin; duplicate sync returns HTTP 409 while a sync is running.

**Why**
- Multi-tenant product boundary requires tenant-scoped connector secrets.
- App credentials remain appropriate for org-wide crawling; delegated OAuth covers Teams/OneNote user notebooks.

**Supersedes**
- Previous env-only SharePoint auth note (pre ADR-0003).

**Operator setup**
- Live Entra + env + in-app steps are documented in [`docs/M365_INCREMENTAL_SYNC_SPEC.md`](M365_INCREMENTAL_SYNC_SPEC.md) → **Operator configuration checklist**.

### Decision 6: Keep scheduled full source-code sync for git repos

**Decision**
- `azure_devops` source code sync still uses clone + ingest, with `delete_chunks_by_repo(...)`.
- Delta hash-skip is used for work-item/wiki/document types; code remains full refresh.

**Why**
- Per-file git diff sync across all providers is higher complexity and error-prone.
- Existing GitHub approach already uses safe full repo refresh semantics.

### Decision 7: Repository-qualified `source_key` for source code (EKR-005, 2026-12-14)

**Problem**
- Source-code points used the relative path as `source_name`, and point IDs plus stale-revision deletion keyed on `tenant:project:source_type:source_name`. Two repositories in one project with the same path (for example `src/app.py`) shared point IDs. On contexto-dev code, ingesting `acme/payments` and then `globex/payments` left 0 `acme/payments` points.
- Synthesis read `repo` from `metadata`, but ingest writes it at the payload top level, so source-code citations returned `repo=None`.
- `_derive_repo_name` kept only the last URL segment, so `github.com/acme/api` and `github.com/globex/api` both became `api`.

**Decision**
- Add a `source_key` payload field, built by `build_source_key` in `backend/app/indexing/source_identity.py`. For `source_code` with a repo it is `provider|repo|relative_path`; for every other source type it equals `source_name`, so their point IDs and delete filters are unchanged.
- `source_name` stays the readable relative path for citations. Payloads also carry `repo` and `repo_provider`.
- Point IDs (`stable_chunk_point_id(source_key=...)`), stale-revision deletion and the legacy delete-before path match on `source_identity_filter`. For source code that filter matches `source_key`, or a pre-`source_key` point with the same `source_name` and `repo`.
- Providers are hosts: `github.com` (GitHub syncer), `dev.azure.com` (Azure DevOps syncer), the URL host (git-URL ingest), `upload` (zip upload). The same GitHub repository indexed by the connector and by URL shares one identity.
- `_derive_repo_name` returns the owner-qualified path (`acme/api`, `group/sub/project`, `org/proj/repo` with Azure `_git/` removed). The git-URL job `source_name` changes accordingly.
- `delete_chunks_by_repo(repo_provider=...)` deletes only that provider's points plus points written before `repo_provider`. The GitHub and Azure DevOps syncers pass `GITHUB_PROVIDER` / `AZURE_DEVOPS_PROVIDER` from `source_identity.py` to both the delete and the ingest. Without this, owner-qualified git-URL names made a GitHub resync of `acme/payments` delete a GitLab `acme/payments` in the same project.
- Not changed: source code is not in the connector delta ledger (repos are replaced through `delete_chunks_by_repo`), and `should_project_source` excludes `source_code`, so neither needed a new identity.
- 2026-12-15: `repo` and `repo_provider` must not contain `|` (`SOURCE_KEY_SEPARATOR`). A property test found `repo='acme/api|v2', path='src/x.py'` and `repo='acme/api', path='v2|src/x.py'` producing the same key, and so the same point IDs. `build_source_key` raises `ValueError`; `POST /api/ingest/source-code` and `/source-code-git` return 422 (the git path also catches `%7C` in the URL). Paths may still contain `|`, and existing keys are unchanged. GitHub and Azure DevOps repo names cannot contain `|`. Guard: `backend/tests/properties/test_source_identity_properties.py`.

**Follow-ups (recorded, not done)**
- KG extraction and `search_chunks_by_source` (MCP `get_document_content`, `rag/knowledge_tools.py`) still key on `source_name`, so two repos sharing a path return interleaved chunks within one project. Synthesis dedups relevant files by `file_path` alone. The legacy delete-before path skips KG cleanup for source code.
- `_derive_repo_name` percent-decodes segments but does not normalise case, and `*.visualstudio.com` URLs yield a different identity than the Azure DevOps syncer. The result is duplicate points, not data loss.
- Zip uploads that omit `repo_name` share `upload|uploaded-repo|...`.

**Constraints**
- Do not fold `source_key` into `source_name`. Citations, contextual prefixes and existing non-code identities depend on `source_name`.
- New repository-scoped source types must pass `repo` and `repo_provider` to `upsert_chunks` or they fall back to path-only identity.
- Legacy points are removed by a re-ingest of the same repository, or by `backend/scripts/cleanup_legacy_source_code_points.py` (see `docs/EMBEDDING_OPS.md`).

---

## Problems faced and the solutions applied

### Problem A: Existing schema bootstrap does not auto-add new tables/columns

**Observed**
- `Base.metadata.create_all()` does not evolve existing DB schemas.

**Solution**
- Added explicit `_ensure_connector_sync_items()` and called it from `init_db()`.
- Follow this exact pattern for every connector-related schema addition.

### Problem B: Source name instability caused potential duplicate drift

**Observed**
- Some existing source naming used mutable labels (for example page title).

**Solution**
- Use stable keys for source identity whenever possible:
  - Confluence: `{space}/{page_id}` (not title)
  - SharePoint documents: `{site_id}/{drive_id}/{item_id}`
  - SharePoint pages: `{site_id}/pages/{page_id}`
  - Teams threads: `{team_id}/{channel_id}/{root_message_id}`
  - OneNote pages: `{owner}/{notebook_id}/{section_id}/{page_id}`
  - Azure DevOps work items: `{project}/work-items/{id}`

### Problem C: Datetime comparisons across providers were inconsistent

**Observed**
- Provider timestamps include timezone offsets / Z suffix and mixed precision.
- DB conventions in project use naive UTC in many places.

**Solution**
- Normalize provider datetimes to naive UTC before compare/store.
- Follow existing project rule: avoid aware-vs-naive arithmetic mismatch.

### Problem D: Frontend setup flow was OAuth-only

**Observed**
- Connector modal assumed redirect-based OAuth connect flow.

**Solution**
- Added explicit non-OAuth setup flows for ADO/SharePoint:
  - ADO: PAT + org/projects/repos/source types
  - SharePoint: sites/libraries + env-backed app credentials
- Route goes through `createConnectorInstance(...)`.

### Problem F: Teams/OneNote UI missing + delegated Graph auth default (2026-08-12)

**Observed**
- Teams/OneNote syncers and discovery APIs existed, but setup modal fell through to “not available”.
- OAuth created instances with `config={}`; Graph auth defaulted to `client_credentials`, breaking `/me/...` discovery.

**Solution**
- Frontend: Slack-style wizards for `teams` / `onenote` — OAuth → discovery checkboxes → PATCH scopes → sync.
  - Discovery: `GET .../teams-channels`, `GET .../onenote-sections`
  - Config keys: `teams_channels` / `onenote_sections` (Graph IDs; names are labels only)
- Backend: OAuth default config sets `auth_mode: "delegated"`; PATCH of M365 scopes also forces `auth_mode: "delegated"` for existing empty instances.

**Invariant**
- Do not PATCH Teams scopes via Slack-style `channels: string[]`. Use `teams_channels` list-of-dicts.

### Problem E: Build verification surfaced unrelated strict typing mismatch

**Observed**
- Frontend build failed in chat typing (`parent_message_id`, `reply_count`) unrelated to connector logic.

**Solution**
- Normalize mapped values in `chat-interface.tsx` with defaults:
  - `parent_message_id ?? null`
  - `reply_count ?? 0`
- Keep connector changes isolated while preserving buildability in touched areas.

---

## Invariants future agents should not break

- Always enforce tenant boundary on connector create/update/list/sync APIs.
- Never store PAT/API keys plaintext; always use `encrypt_auth_data`.
- Always close DB sessions in helper/task code (`SessionLocal()` + `finally: close()`).
- For poll-based providers:
  - use cursor where API supports updated-since
  - hash-skip unchanged content
  - reconcile deletions only after a complete listing, scoped by `source_name_prefix` (see Decision 3a)
  - process provider tombstones when the API returns them (SharePoint drive delta, Teams `deletedDateTime`)
- Keep source identity stable (`source_name`) so dedup/deletes remain correct.
- Source code identity is `source_key = provider|repo|relative_path` (Decision 7). Pass `repo` and `repo_provider` for every repository-scoped ingest. Neither may contain `|`.
- Teams/OneNote instances must keep `config.auth_mode == "delegated"` so Graph uses the OAuth user token for `/me` discovery and sync.
- Any new source type must be added in:
  - `Citation.source_type` (`backend/app/models/schemas.py`)
  - synthesis evidence labels (`backend/app/agents/synthesis.py`)
  - frontend citation union (`frontend/src/types/index.ts`)

---

## Connector framework runtime (CF-1, 2026-12-15)

Decision record: [`ADR-0005`](./architecture/ADR-0005-connector-framework.md). Spec: [`CONNECTOR_FRAMEWORK_SPEC.md`](./CONNECTOR_FRAMEWORK_SPEC.md).

### What changed

- Every full sync (Celery `sync_connector_instance`, API BackgroundTasks fallback) calls `run_connector_sync()` in `backend/app/connectors/framework/fetch.py`. The old `_run_sync_core` and the GitHub per-repo fan-out are gone.
- An attempt is a `sync_logs` row with a window, config hash, checkpoint, staged cursor and counters. `attempts.start_attempt()` resumes a failed or canceled attempt with the same config hash from its checkpoint and window. Three failed attempts in a row that fetched nothing start fresh.
- `registry.build_connector()` returns `JiraConnector` for Jira and `LegacySyncerConnector(get_syncer(instance))` for everything else.
- The legacy adapter redirects `_ingest_text` and `_ingest_if_changed` into a bounded queue and stages cursor writes (`BaseSyncer._write_cursor_payload`). `_ingest_if_changed` touches the ledger row at fetch time so a later `_reconcile_deletes` in the same sync still sees the item.
- `BaseSyncer.checkpoint_units()` / `sync_unit()` let a syncer checkpoint per unit. GitHub returns its repos, so a crash on repo 3 resumes at repo 3.
- Index stage (`framework/index.py`): one ledger SELECT per batch, hash skip, tenant and project from the instance row, per-document ingest errors recorded in `connector_sync_errors`. A batch where every attempted document fails raises, which fails the attempt and drops its staged cursor.

### Native Jira rules

- One search page of one project per `load_from_checkpoint` call. JQL adds `updated <= window_end` (rounded up to the minute) and orders by `updated ASC, key ASC`.
- 401/403 raise `PermanentSyncError`; the instance goes to `error`.
- 400/404 for a project record an entity failure `project:{KEY}`. That project keeps its cursor and, while the failure is unresolved, syncs from `min(cursor, failed window start)`.
- A comment fetch failure records a document failure and skips the issue. The project cursor stops at that issue's `updated` time so the next attempt fetches it again.
- Deletes happen only in `framework/prune.py`: a slim key listing of every configured project, skipped when any project fails to list or the listing is empty while the ledger has Jira rows. Candidates then pass through `confirm_missing()` before any chunk is deleted. Removed projects are pruned by the same listing. Pruning runs after a successful attempt when `prune_freq_seconds` (default `CONNECTOR_FULL_RECONCILE_INTERVAL_HOURS`) has elapsed since `last_pruned_at`.

### Problems and fixes

- **GitHub per-repo tasks conflicted on the instance lock.** The parent task dispatched one task per repo, and each one called `acquire_sync_lock`, so all but the first were skipped. Fixed by running repos as checkpoint units inside one attempt.
- **Failed syncs advanced cursors.** Legacy syncers wrote cursors mid-run. The adapter now stages them, and `try_finalize` applies them only when the attempt completes.
- **Jira comment failure failed the whole project.** It now fails one document, and the cursor floor keeps that issue in the next window.

### Known risks

- Resolved in CF-6: the native connector uses `POST /rest/api/3/search/jql` with `nextPageToken` (Atlassian deprecated the old `/rest/api/3/search` on Jira Cloud).
- JQL dates use the API user's timezone, while cursors are UTC. The 10-minute poll overlap and minute rounding do not cover large offsets; set the Jira API user's timezone to UTC.
- Slim listing pages ordered by key, so an issue deleted mid-listing can shift a live issue out of the listing. `JiraConnector.confirm_missing()` therefore looks up every prune candidate in a still-configured project and deletes only on a 404. Any other status keeps the row. Rows of removed projects are deleted without a lookup.

## Connector framework index queue (CF-2, 2026-12-15)

### What changed

- `run_attempt(..., dispatcher=)` hands each batch to a dispatcher (`framework/batches.py`). `InlineDispatcher` indexes in the fetch process and is used when `USE_CELERY=false` and in tests. `StagedBatchDispatcher` stores the batch in `connector_doc_batches` and enqueues its id.
- Celery `sync_connector_instance` passes `enqueue_index_batch` when `USE_CELERY=true`. `index_connector_batch` runs on the `connector_index` queue (`celery_app.task_routes`). `task_queues` lists `celery` and `connector_index`, so workers started without `-Q` consume both.
- `process_batch` rereads the instance, rejects a batch whose `tenant_id` differs from the instance (recorded in `connector_sync_errors`, batch deleted, nothing indexed), indexes, deletes the batch row, increments `batches_done`, then calls `finalize_attempt`. The conditional UPDATE in `try_finalize` lets exactly one caller (fetch or the last index task) finalize. Pruning runs from `framework/finalize.py` for whichever caller finalized.
- Batches of an attempt that already failed are still indexed. They never finalize it.
- Retries: 5 with exponential countdown capped at 600s. A permanent error or exhausted retries calls `abandon_batch`: the attempt fails, its checkpoint is set to null, and the staged cursor is dropped. The next attempt starts from the old cursor, so the lost batch is fetched again.

### Decisions

- Payloads hold `ConnectorDocument.model_dump(mode="json")` only. Tenant and project come from the instance row at index time, never from the queue message.
- Backpressure: fetch waits while `batches_queued - batches_done >= CONNECTOR_MAX_PENDING_BATCHES` (default 8) and raises when the attempt is no longer running (abandoned batch, later a cancel).
- Stall guard: a fetch task waiting on backpressure holds a worker slot. With `--concurrency=1`, or when every slot runs a waiting fetch, the index tasks it waits on never run. After `CONNECTOR_BATCH_STALL_SECONDS` (default 600) with no drop in pending batches, fetch raises. The attempt fails with its checkpoint, staged batches still index, and the Celery retry resumes from the checkpoint.

### Constraints

- Only the fetch loop calls `mark_batch_queued`; its return value is the batch number.
- Do not run a worker with `-Q celery` alone while connector syncs run on Celery; batches would never index and fetch would stall.

## Connector framework scheduler and stop signal (CF-3, 2026-12-15)

### What changed

- Beat runs `check_for_connector_runs` every 60 seconds instead of syncing every active instance each `SYNC_INTERVAL_HOURS`. The task takes a Redis lock (55s TTL, token-checked release), then `scheduler.dispatch_due_instances` enqueues up to `CONNECTOR_MAX_DISPATCH_PER_TICK` due instances, least recently synced first. `check_and_sync_connectors` remains as an alias for queued messages.
- `should_sync` rules: only `active` instances; never while any run (attempt or webhook) is in progress; never synced means due; after N consecutive failed attempts, due `min(300 * 2^(N-1), refresh)` after the last; otherwise due `refresh + jitter` after the later of `last_sync_at` and a trailing cancel. `refresh` is `refresh_freq_seconds` or `SYNC_INTERVAL_HOURS`. Jitter is up to 10% of refresh, derived from the instance id.
- Fences: dispatch sets `contexto:connector_fence:sync:{id}` (NX, `CONNECTOR_FENCE_TTL_SECONDS`). `sync_connector_instance` clears it when it returns, or after its last retry fails. A failed enqueue clears it at once.
- Stop signal: `POST /api/connectors/instances/{id}/sync/cancel` (curator or admin) sets `sync_logs.cancel_requested_at`. The fetch loop checks it, plus the instance status, before every slice and every batch. A stop marks the attempt `canceled`, keeps the checkpoint, and never applies the staged cursor. The next attempt resumes from the checkpoint. Pausing or deleting the instance stops the attempt the same way.
- Queues: `celery`, `connector_fetch` (sync tasks), `connector_index`, `connector_webhook` (webhook tasks), `connector_prune` (CF-4). Workers without `-Q` consume all five.
- Frontend: stop button on a syncing instance row (`instance-row.tsx`); the sync log drawer shows `canceled` and `completed_with_errors` through `lib/sync-log-status.ts` (exhaustive switch over `SyncLogStatus`).

### Decisions

- The stop signal lives in Postgres, not Redis, so it works for the BackgroundTasks path with Celery off.
- A dead worker leaves its attempt `running` with nobody reading the signal. A second cancel request at least 5 minutes (`attempts.CANCEL_FORCE_AFTER`) after the first cancels the attempt directly and returns `{"status": "canceled"}`.
- Webhook runs are single-event syncs without checkpoints, so cancel returns 409 when only a webhook run is active.
- `error` instances are not scheduled. They hold a permanent failure (expired credentials) that a person must fix; retrying them hits the provider with bad credentials.
- With Celery off, coordination is in memory (one process).

### Problems and fixes

- **Legacy slice close hung with a full queue.** When the fetch loop stopped mid-slice, `LegacySyncerConnector` canceled the syncer task, whose `finally` then awaited `queue.put(_DONE)` on a full queue that nobody read. The task skips that put when it is being canceled. Guard: `test_closing_a_legacy_slice_with_a_full_queue_does_not_hang`.

### Known risks

- `SYNC_STALE_AFTER` (6 hours, `sync_lock.py`) fails any attempt that started more than 6 hours ago, even when it is still making progress. The next attempt resumes from the checkpoint, but the first worker keeps running until its next stop check raises. A heartbeat column would fix this.
- The manual sync endpoint does not set a fence. If Beat dispatches the same instance at the same time, the second task skips at `start_attempt` ("sync already running").

## Connector framework prune task (CF-4, 2026-12-15)

### What changed

- Beat `check_for_pruning` runs every 300 seconds under its own Redis lock. `scheduler.dispatch_due_prunes` enqueues `prune_connector_instance` on `connector_prune` for active instances whose connector has a slim listing (`registry.supports_pruning`, currently Jira and Confluence), whose prune interval elapsed (`prune_freq_seconds` or `CONNECTOR_FULL_RECONCILE_INTERVAL_HOURS`), and that have no run in progress. Prune fences use their own key (`contexto:connector_fence:prune:{id}`), separate from sync fences.
- `prune.run_prune` takes the instance lock as a `sync_logs` row of type `prune`, so no sync attempt or webhook overlaps the listing, and closes the row with the outcome: `completed` with `items_synced` = removed, `completed_with_errors` with the skip reason (listing failed, empty listing with ledger items, confirmation failed), or `failed`. It never touches `last_sync_at` or the instance status.
- After a skipped or failed prune, the next one waits `PRUNE_RETRY_AFTER` (1 hour), so a broken listing does not hit the provider every tick.
- Index workers no longer prune. With Celery off, the inline attempt still runs `run_prune` after finalize when due.
- `prune_instance` keeps ledger rows whose `last_seen_at` is after the listing started.
- `attempts.NON_ATTEMPT_SYNC_TYPES` (`webhook`, `prune`): these rows hold the lock but are excluded from resume, window, failure backoff and cancel.

### Problems and fixes

- **A prune row would have blocked checkpoint resume.** `start_attempt` looked at the latest non-webhook row; a completed prune after a failed attempt would have made the failed attempt look superseded, and `should_sync` would have reset its failure backoff. Both now exclude `NON_ATTEMPT_SYNC_TYPES`. Guards: `TestPruneLogsAreNotAttempts`.

### Known risks

- Webhook events that arrive during a prune are skipped (`sync already running`), as they already were during a full sync. Delta cursors catch the change on the next attempt.
- While a prune runs, the instance row shows as syncing and the stop button returns 409.

## Connector framework API budget and Graph tokens (CF-5, 2026-12-15)

### What changed

- `app/connectors/rate_limit.py`: `SourceApiLimiter.acquire(key, per_second=)` waits until the key's per-second budget has room and no pause is active. `report_retry_after(key, seconds)` pauses every caller on the key (never shortens a longer pause; capped at 300s). Redis backs it when `USE_CELERY=true` (Lua scripts on the server clock, keys `contexto:api_budget:{key}:{second}` and `contexto:api_pause:{key}`); an in-memory backend serves `USE_CELERY=false`. `parse_retry_after` reads delta-seconds and HTTP dates.
- Graph: `graph/session.py` `graph_client_for_instance(instance)` builds a `GraphClient` that asks a `GraphTokenProvider` for a token and draws from budget key `graph:{entra_tenant_id}:{client_id}` (`CONNECTOR_GRAPH_REQUESTS_PER_SECOND`, default 8) before every request. A 429 reports `Retry-After` to the shared key instead of sleeping in one worker. SharePoint, Teams, OneNote syncers and the four Graph picker endpoints use it.
- Native Jira: `JiraConnector._send` draws from `jira:{base_url}` (`CONNECTOR_JIRA_REQUESTS_PER_SECOND`, default 10) and retries a 429 up to `MAX_RATE_LIMIT_RETRIES` (3) after reporting `Retry-After`.
- Tokens: the OAuth callback stores `expires_at` (`credentials.build_oauth_auth_payload`). `GraphTokenProvider` caches the token in memory and refreshes 5 minutes before expiry. App (client credentials) tokens request a new token without a lock or persistence. Delegated tokens refresh under the coordinator lock `graph_token_refresh:{instance_id}` (60s TTL); a caller that waits on the lock, or gets it after another worker refreshed, re-reads the stored token and reuses it. The rotated refresh token and new `expires_at` are written back encrypted.
- `request_graph_token` maps 400 (`invalid_grant`) to `GraphAuthError` alongside 401/403.

### Problems and fixes

- **Delegated Graph tokens never refreshed.** `acquire_graph_token` returned the stored `access_token` whenever one existed, and the callback stored no expiry, so Teams and OneNote syncs failed with 401 about an hour after consent. Now expiry-based, with unknown-age tokens refreshed when a refresh token exists. Guards: `tests/test_graph_token_provider.py`. Logged in `docs/engineering/issues.md`.
- **App tokens expired during long syncs.** A `GraphClient` held one token string for the whole sync. The provider now runs before every request.
- **Tests and the daily Redis.** `USE_CELERY` defaults to true, so `get_api_limiter()` would connect to `localhost:6379` from tests. `tests/conftest.py` patches it with an in-memory limiter and sets both budgets to 0 (unlimited). The Redis Lua scripts have an `integration` test against `CONTEXTO_TEST_REDIS_URL` (default dev Redis `127.0.0.1:6380/15`), skipped when unreachable.

### Constraints

- New provider HTTP code takes a limiter key per credential, not per instance. Two instances on one Graph app share Graph's throttle, so they share the budget.
- Never write tokens to logs. `graph_delegated_token_refreshed` logs only the instance id.

### Known risks

- Defaults (8 Graph, 10 Jira per second) are conservative guesses, not published limits. Raise them per deployment when 429s stay rare.
- Legacy syncers other than the Graph ones (GitHub, Slack, Confluence, Azure DevOps) do not use the limiter yet.
- A refresh token revoked upstream fails the attempt with `GraphAuthError`; the user must reconnect.

## Connector framework native Confluence and Jira enhanced search (CF-6, 2026-12-15)

### What changed

- `native/confluence.py` `ConfluenceConnector` replaces the legacy syncer for full and scheduled syncs. One call fetches one CQL page of one space (`space = "KEY" AND type = page AND lastmodified >= since AND lastmodified <= window end ORDER BY lastmodified ASC`, `expand=body.storage,version`, 25 per page). The checkpoint holds the provider's relative `_links.next` path, so a failed attempt resumes on the same page.
- Same guarantees as Jira: a cursor per space in the scoped sync state (existing legacy cursors are reused), a 400/404 space is an entity failure that keeps its cursor and is retried from it, 401/403 fail permanently, deletes come only from pruning.
- Slim listing: CQL per space without bodies, 100 IDs per page. `confirm_missing` deletes rows of removed spaces without a lookup, and otherwise calls `GET /rest/api/content/{id}?expand=space`. It deletes on 404, `status == "trashed"`, or a page now in another space. Any other status keeps the row.
- Budget key `confluence:{base_url}` (`CONNECTOR_CONFLUENCE_REQUESTS_PER_SECOND`, default 10).
- Jira moved to `POST /rest/api/3/search/jql` with `nextPageToken`; the checkpoint stores `page_token` instead of `start_at`. A checkpoint saved before the change restarts its project at the first page; content hashes stop unchanged issues from re-embedding.
- `native/atlassian.py` holds what Jira and Confluence share: `AtlassianSite` (bearer token, budget, 429 retries), `configured_scopes`, `initial_scope_since`, `scope_cursor_payload`, `ceil_minute`.
- `syncers/confluence.py` is a webhook-only stub. `BaseSyncer._run_scoped_delta_sync` had no other caller and was removed with its tests; `tests/test_native_confluence_connector.py` covers those cases.
- 2026-12-21: `JiraSyncer.sync_incremental` indexes `jira:issue_created` and `jira:issue_updated` through the same `issue_to_document` shape as the poll (`source_name` `PROJECT/KEY`, `source_type` `jira_issue`) and records a `connector_sync_items` row. It does not advance the per-project poll cursor, so the next poll still covers issues the webhook did not deliver. Unrelated events, including deletes, stay no-ops.

### Problems and fixes

- **Following a provider link.** The checkpoint stores a URL path that came from the provider. `_next_path` accepts only a relative `/rest/api/content/search?...` path and the connector prefixes the configured `base_url`, so a tampered or unexpected link fails the attempt instead of sending the bearer token to another host. Guard: `test_foreign_next_link_is_not_followed`.
- **Pages that move between spaces.** The listing of the old space no longer has the page, but the page still exists, so a 404-only check would keep a stale `OLD/{id}` row forever. `confirm_missing` compares the page's current space.

### Known risks

- CQL `lastmodified` uses the API user's timezone, like JQL. Set the API user's timezone to UTC.
- Confluence webhooks still do nothing; changes arrive on the next scheduled sync.
- Page IDs that are not numeric (not produced by Confluence) are skipped by `confirm_missing` with a warning and kept.

## GitHub connector end-to-end check (2026-12-15)

`backend/scripts/e2e_connector_github.py` runs the framework against a real repository on the dev stack: the :8100 API, a dev Celery worker and beat, dev Postgres :5433 and dev Qdrant :6334. It refuses to run against other ports. It reads the expected documents from the GitHub API before syncing, then checks the API, the database, Qdrant (over REST, independent of `app.vectordb`), a scoped chat answer, and optionally the worker log.

```bash
# dev worker and beat must run current code (start-dev.sh, or restart them)
cd backend && GITHUB_E2E_TOKEN="$(gh auth token)" python scripts/e2e_connector_github.py \
  --worker-log /tmp/contexto-dev-worker.log   # with the env from start-dev.sh
```

It creates a throwaway tenant and project through the API and seeds the OAuth instance row directly with `encrypt_auth_data`, because `POST /api/connectors/instances` accepts only token and API-key connectors. Unless you pass `--keep`, it deletes the tenant, project and points at the end.

### Result against `jeevan-vj/kids-chess-teacher`

39 of 39 checks pass after the delete fix below (the first run: 38 of 38 with the delete gap). Source types: repository, issues, pull_requests, commits, readme.

- One attempt per trigger, `completed`; `docs_fetched=3` (two commits and the README document); one batch queued and indexed; no `connector_sync_errors`; staged batches deleted.
- Qdrant holds exactly the expected source names: `README.md` (`source_code`, from the clone; `index.html` is skipped because `.html` is not in `SUPPORTED_EXTENSIONS`), two `{repo}/commit/{sha}` points and `{repo}/README.md` (`document`). No issue or PR points. Every point carries the E2E tenant and project. No point for the repo exists in another tenant.
- A scoped chat answer cites `{repo}/README.md` and covers coordinates A1 to H8.
- A second sync leaves chunk counts identical. Each connector task ID reaches the worker once.
- `DELETE /api/connectors/instances/{id}` removes the instance, attempts, errors and batches, and every Qdrant point of the instance.

### Fixed: deleting an instance left its evidence

The first run found that all 4 points stayed in Qdrant after the delete and stayed retrievable, because `delete_instance` only deleted the row and the cascades cover Postgres only. A user who removed a connector to withdraw a source still got citations from it.

- `delete_chunks_by_connector_instance` in `backend/app/vectordb/delete.py` deletes points matching `metadata.connector_instance_id` in the instance's tenant, and its project when set. A tenant-wide instance (`project_id` null) is purged from every project of its tenant.
- `delete_instance` purges first and deletes the row second. If Qdrant fails it returns 503 and keeps the row, so a retry finishes the job and nothing is orphaned.
- Cloned code chunks (GitHub `_sync_code`, Azure DevOps `_sync_repos`) now carry `provider` and `connector_instance_id` in `metadata` through the new `extra_metadata` argument of `ingest_source_directory`. Code chunks indexed before this change get the tag on the next sync, which deletes and re-clones the repo.
- Rejected: rebuilding repo names at delete time and calling `delete_chunks_by_repo`. Azure DevOps derives repo names from per-project config, and the instance id filter covers staged documents and code with one query.
- Tests: `backend/tests/test_connector_instance_purge.py`. The E2E check now asserts zero points after the delete (39 of 39).

Known limits: points written before August 2026 carry no `connector_instance_id` and are not matched. Two instances in one project that sync the same repo share its code chunks; deleting the one that synced last removes them until the other syncs again. An index task already running when the delete lands can write points after the purge. The Neo4j and KG projections are not purged; rebuild them.

### Browser check on :3100 (2026-12-15)

Same repo, driven through the UI with Chrome DevTools, signed in as the Apex scenario user. The instance was seeded paused with the script helpers, because OAuth connectors cannot be created without a GitHub OAuth app.

Rerun it with the project skill `.cursor/skills/contexto-browser-verification/SKILL.md`. It lists the 12 steps with their backend assertions, and `backend/scripts/e2e_ui_fixture.py` provides `seed`, `activate`, `count` and `cleanup`. The dev API runs with `AUTH_DISABLED=true`, so the browser pass does not test auth or tenant isolation.

- Pass: the Connected tab lists the instance (paused, 1 repo, Never synced, Sync disabled). Settings opens the GitHub wizard with the configured repo preselected, listing repos through the stored token. Sync shows live progress, a Stop button, and disables Disconnect while running. Sync History shows `Full completed, 3 items indexed, 0 failures`. Chat answers from the README and shows 2 sources linking to the README on GitHub. Disconnect leaves 0 points for the workspace and removes the instance and its logs; the health banner then reports no indexed chunks.
- Fixed: the disconnect confirm said "Synced data will remain in the knowledge base", which the purge made false, and a failed delete (the new 503) threw without feedback. `frontend/src/components/connectors/instance-row.tsx` now exports `DISCONNECT_CONFIRM_MESSAGE` and `disconnectErrorMessage`, and shows the API detail under the row. Tests: `instance-row.test.ts`.
- Fixed: API datetimes were naive UTC without an offset, so the browser parsed them as local time. With UTC+13 a sync that just finished showed "Last sync: 13h ago" and Sync History showed the previous day. Responses now carry `+00:00`; see "API datetimes rendered in local time" in `docs/engineering/issues.md`.
- Open: no UI control resumes a paused instance (`ConnectorConfigUpdate` has no status field).
- Open: the "No ingestion jobs found" banner stays after a connector sync indexed the scope; it counts upload jobs only.
- Open: the README appears twice as evidence (cloned `source_code` chunk and `readme` document) with the same GitHub link.
- Open: the answer's bullet list renders inline in one paragraph.

### Payload contract the check pins

- Code chunks from the clone carry top-level `repo` and `repo_provider="github.com"` (`GITHUB_PROVIDER` in `app/indexing/source_identity.py`), plus `metadata.connector_instance_id`. `delete_chunks_by_repo` and source identity filter on the top-level fields.
- Documents staged through the framework (commits, issues, PRs, README, docs) carry `repo` and `connector_instance_id` under `payload.metadata`, not at the top level, because `ingest_text_content` nests connector metadata. Readers (`synthesis.py`, `context_graph`) fall back to `metadata.repo`. A Qdrant filter on top-level `repo` misses these points.
- The legacy adapter writes no `connector_sync_items` rows for GitHub, so a re-sync re-embeds every document. Counts stay stable because upserts replace by source identity.

### Problems found while running it

- The dev database was at Alembic `0005` while the code needed `0008`, and the dev worker was started before CF-2, so it did not know the connector queues. Run `alembic upgrade head` and restart the worker and beat after pulling connector framework changes. See `docs/engineering/issues.md`.
- The first draft of the check expected top-level `repo` on staged documents and `repo_provider="github"`. The code was right in both cases; the check now asserts the contract above.
- Celery's banner shows every queue as `exchange=celery key=celery`. A fan-out to all five queues was a plausible risk, but the worker-log check saw each task ID once.

---

## Practical extension template (recommended)

1. Add connector in `registry.py` with correct `auth_type`.
2. Add config/env fields only if provider needs global credentials.
3. Implement syncer with provider fetch logic only.
4. Reuse BaseSyncer delta helpers for ingest/cursor/reconcile.
5. Register syncer in `get_syncer()`.
6. Add source-type literals and synthesis labels.
7. Add API wizard/proxy endpoints only when needed.
8. Add tests:
   - API create/update auth + tenant isolation
   - syncer empty config + happy path + delta behavior
   - delta helper roundtrip (cursor/hash/reconcile)

---

## 2026-08 security hardening update (STAB-001 / STAB-002)

### Decision: Signed OAuth state is mandatory for connector callback binding

- `GET /api/connectors/oauth/{id}/authorize` now requires authenticated user access to `tenant_id`.
- OAuth state is a signed JWT (`purpose=connector_oauth`) with `tenant_id`, `user_id`, `connector_id`, optional `project_id`, and expiry.
- Callback rejects tampered/expired/foreign-tenant state and re-checks tenant membership before creating `ConnectorInstance`.

### Decision: Webhooks fail closed outside local environment

- Added `APP_ENV` (`local` | `staging` | `production`) config.
- GitHub and Jira webhooks now enforce HMAC when a secret is configured.
- If webhook secret is missing and `APP_ENV != local`, requests fail closed with 503 (not processed).
- Local development may run with empty secret, but signature bypass is logged and should never be used in staging/production.

### Constraints for future connector work

- Do not reintroduce unsigned JSON OAuth state in any connector auth path.
- Keep webhook verification behavior consistent across providers: missing/invalid signatures must not process events in non-local environments.
