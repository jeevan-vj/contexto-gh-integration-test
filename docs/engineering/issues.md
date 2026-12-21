# Engineering issues knowledge base

Use this file to capture difficult bugs and platform constraints that should not be rediscovered in future sessions.

## Troubleshooting quick reference

Moved from `AGENTS.md` on 2026-12-15. Commands assume the isolated checkout on :8100.

### A moved or deleted conversation still appears in task recall (2026-12-22)

`chat_ingest.py` can finish indexing a summary after a session changes tasks.
The old vector still matches the original task filter. A delayed-write probe on
development Postgres and Qdrant reproduced one raw hit after reassignment.

`agents/retrieval.py` checks the indexed identity against the current session
and task together before ranking. A database error omits optional task memory
without dropping ordinary evidence. `vectordb/search.py` excludes conversation
memory from general and by-source lookups. Preserve both controls.

Run `tests/test_task_conversation_memory.py` and `tests/test_provider_context_contract.py`
to check eligibility and serialized model input. This check does not purge vectors
or distinguish a move away and back to the same task. That requires a membership revision.

### Backend will not start

- Check that `.env` exists (copy `.env.example`), and that Postgres and Qdrant are up (`docker compose -f docker-compose.dev.yml up -d postgres qdrant redis neo4j`).
- Missing dependencies: `pip install -e ".[dev]"`.
- "No workspaces" after adding a column: the `_ensure_*` backfill in `init_db()` or `alembic upgrade head` did not run. Restart the backend or apply the migration.

### Chat is empty, stuck or slow

- Empty answer: confirm the tenant/project has chunks (`curl http://localhost:6334/collections` on dev, `:6333` on prod) and read backend logs.
- Stuck on "Searching knowledge base…" or "Generating answer": large Ollama models (for example `qwen3.5`, 9.7B) take 60s+ with RAG context. Use `llama3.2:1b` for dev. This is not a frontend hang.
- The Postgres LLM knowledge graph was removed (ADR-0009). Slow local answers are the chat model, not `RAG_KG_ENABLED`.
- `synthesis_started` followed by `insufficient_quota`: the UI picked a provider whose key has no quota.
- Model picker shows OpenAI models while `LLM_PROVIDER=ollama`: the picker lists every provider with a key. Default selection uses `_configured_model_matches()` in `backend/app/llm/factory.py` (`qwen3.5` matches `qwen3.5:latest`).

### Chat shows raw JSON or evidence arrays

- Local models may return `{"answer": ..., "citation_ids": [...]}` instead of the delimiter format, or append `Evidence:` plus the retrieved chunk array.
- Backend: `_detect_synthesis_stream_format()`, `_invoke_llm_streaming()` and `_strip_echoed_evidence_suffix` in `backend/app/agents/synthesis.py`. Tests: `backend/tests/test_synthesis_streaming.py`.
- Frontend: `normalizeAssistantAnswer()` in `frontend/src/lib/assistant-answer.ts` strips wrappers from history, saved messages and the live bubble.
- Restart the backend after synthesis changes.

### Frontend cannot reach backend

- `NEXT_PUBLIC_API_BASE_URL` must point at the backend you started (`http://127.0.0.1:8100` for dev). Port 8000 is the daily production instance.
- `BACKEND_CORS_ORIGINS` must include the frontend origin.

### Local health panel warnings (`GET /api/local/health?tenant_id=&project_id=`)

- `qdrant`: Qdrant unreachable at `QDRANT_URL` or collection missing.
- `indexed_chunks`: ingest content or sync a connector for that scope.
- `index_embedding_match`: re-index after changing embedding provider or model.
- `latest_reindex` is **ok** with no `ReindexJob`; ingest already wrote the index.
- `chat_provider` / `embedding_provider`: fix credentials or model config in `.env`.
- `context_graph`: the Neo4j projection is enabled but unreachable. The old `kg_local_latency` check was removed with the Postgres KG.

### Connector sync

- Every API request hangs: sync threads exhausted the DB pool. Restart the backend, then check that the syncer opens its own `SessionLocal()` and reports progress through `_report_progress()`.
- 500 on `/status`: naive versus aware datetime mismatch. Use `app.timeutil.utc_now_naive()`.
- Generate a Fernet key: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
- Generate a webhook secret: `python -c "import secrets; print(secrets.token_hex(32))"`.
- Local webhook testing: `ngrok http 8100`.
- Manual sync returns `sync_started` but no sync log row ever appears: the dev worker is not running or runs code from before the connector queues existed. Check `alembic current` against `alembic heads` with the dev env, upgrade, then restart the worker and beat. A worker started from an agent shell with `nohup ... &` dies when that shell call returns; run it as a long-lived background command (2026-12-15, GitHub E2E check in `docs/CONNECTOR_EXTENSION.md`).
- `backend/.env` points at the production ports (5432, 6333, 6379). Scripts that import `app` without `apply_dev_runtime_overrides` from `scripts/dev-common.sh` talk to production data. `scripts/e2e_connector_github.py` refuses to run unless the dev ports are set.

## Issue

API datetimes rendered in local time (2026-12-15)

### Symptoms

- In UTC+13 a connector that had just synced showed "Last sync: 13h ago", and Sync History dated the run the previous day.

### Root Cause

Postgres columns store naive UTC (`utc_now_naive()`), and Pydantic serialized them as `2026-12-14T23:50:02` with no offset. ECMAScript parses an ISO date-time without an offset as local time, so every `new Date(value)` in the frontend shifted by the browser's UTC offset. The chat SSE `done` fields (`app/api/chat.py`) and `index_updated_at` (`app/api/llm_status.py`) had the same shape through `.isoformat()`.

### Solution

- `app.timeutil.utc_isoformat()` returns ISO 8601 with `+00:00`, treating naive input as UTC and converting aware input.
- `UtcDatetime` in `app/models/schemas.py` applies it as a JSON-only `PlainSerializer`. Every response schema datetime uses it. Python-mode `model_dump()` still returns `datetime`, and storage stays naive.
- The two hand-built payloads call `utc_isoformat()`.
- `tests/test_utc_serialization.py` fails if any schema declares a bare `datetime` field.

Use `UtcDatetime` for new schema fields and `utc_isoformat()` for hand-built JSON. Do not call `.isoformat()` on a DB datetime in a response.

### Verification

Backend 1360 passed, 12 skipped. On :8100, `/api/ingest/jobs` and `/api/llm/index-metadata/2` return `+00:00`. In Chrome (Pacific/Auckland) the new string parses to 18.9h ago, and the same value without the offset parses to 31.9h.

## Issue

Backend tests sent deletes to the production Qdrant (2026-12-15)

### Symptoms

- The production Qdrant (`contexto-infra-prod-qdrant-1`, :6333) logged pairs of `POST /collections/knowledge_chunks/points/delete` milliseconds apart, with no upserts or searches around them, at times matching backend test runs.

### Root Cause

`tests/conftest.py` set `QDRANT_URL=http://localhost:6333`, which is the production Qdrant on this machine. `TestIngestionDualVectors` in `tests/test_hybrid_search.py` mocked `app.ingestion.common.get_qdrant_client` but not the client used by `delete_chunks_by_source`, which `upsert_chunks` calls on its legacy delete-before path. `get_qdrant_client` is `lru_cache`d, so whether the call reached a mock or a real client depended on test order: in full runs the `client` fixture usually cached a mock first, while `-k` runs and isolated-tree runs created a real client. Each leaked call deleted `tenant_id=1, project_id=1, source_name="doc.pdf"`. Whether production held a matching point is unknown.

### Investigation

Found while adding a Qdrant delete to `DELETE /api/connectors/instances/{id}`: the old delete test passed without mocking Qdrant. Pointing `QDRANT_URL` at an unroutable port made exactly these two tests fail with `Connection refused`.

### Solution

- `tests/conftest.py` sets `QDRANT_URL=http://127.0.0.1:9`, so any unmocked Qdrant call fails the test instead of reaching a real server.
- Both tests patch `app.vectordb.delete.get_qdrant_client`.

### Verification

Backend suite 1295 passed, 12 skipped with the unroutable URL. The production Qdrant logged no requests during the run.

## Issue

Chat SSE stream ended at synthesis, dropping later pipeline events

### Symptoms

- `status` and `agent_step` events from `verify`, `mode_router`, and mode nodes never reached the browser.
- With verify retries enabled, the second synthesis pass streamed into nothing; `done.answer` held the second-pass answer while the user had watched the first.
- The route stopped polling for client disconnects once synthesis finished.

### Root Cause

`_invoke_llm_streaming` pushed `None` onto the shared stream queue in its `finally`. The route treated `None` as end of stream and blocked on `await task` without reading the queue, but the graph continues `synthesis → verify → (retrieve | mode_router → mode node)`.

### Investigation

Found while comparing Contexto's streaming with t3code (`docs/CHAT_STREAMING_HARDENING_BACKLOG.md`). Reproduced with a fake graph that calls the real `_invoke_llm_streaming` and then emits a verify step: the step was missing from the SSE output.

### Solution

- `STREAM_END` in `backend/app/agents/stream_events.py`, put only by `_invoke_graph_to_queue` in `backend/app/api/chat.py` after `agent.invoke` returns or raises.
- Synthesis no longer emits a sentinel. `_emit_answer_reset_for_retry` emits `answer_reset` when `verify_pass > 0`.
- `done.answer_revised` compares the whitespace-normalized streamed text with the saved answer.
- Frontend: `answer_reset` case in `chat-stream-client.ts`; `dropPendingTokens()` on the flush scheduler.

### Verification

`backend/tests/test_chat_stream_lifecycle.py` (9 tests), `test_synthesis_streaming.py::test_invoke_llm_streaming_does_not_emit_end_sentinel`. Backend suite 1050 passed, 12 skipped. Frontend 96 passed. Live run on :8100: `status:verify`, `status:mode_router`, `status:mode_passthrough` now arrive after the token frames.

## Issue

Backend tests wrote chat run keys to the production Redis and hung the suite

### Symptoms

- The full backend suite hung at `test_chat_clarify_fast_path_skips_graph` after the STREAM-008 run log landed.
- Chat route tests created `chat:run:<uuid>` streams on `localhost:6379`, the production Redis.

### Root Cause

- Test settings kept `USE_CELERY=true` and the default `REDIS_URL=redis://localhost:6379/0`, so `get_run_event_log()` picked `RedisRunEventLog`.
- `get_run_event_log()` is `lru_cache`d. Its `redis.asyncio` client bound to the event loop of the first `TestClient`. Later `TestClient` instances run their own loops, and calls on the old client blocked.

### Investigation

The hang started with the STREAM-008 run log. Under test settings `get_run_event_log()` returned `RedisRunEventLog`, and forcing the in-memory backend removed the hang.

### Solution

`backend/tests/conftest.py` sets `CHAT_RUN_LOG_BACKEND=memory`, and points `REDIS_URL` and `CELERY_BROKER_URL` at `redis://127.0.0.1:9/0` so an unmocked Redis call fails instead of reaching 6379 (same pattern as `QDRANT_URL`). `test_chat_runs.py::test_tests_never_use_the_redis_run_log` asserts the backend type.

### Verification

Backend suite 1475 passed, 15 skipped with the dead URLs. The Redis backend test passes with `CONTEXTO_TEST_REDIS_URL=redis://127.0.0.1:6380/15 pytest -m redis tests/test_chat_runs.py`.

### Prevention

Every new client with a production default (`*_URL` in `app/config.py`) needs a dead address in `conftest.py`. Keys already written to 6379 before the fix match `chat:run:*`. Streams that reached a terminal frame expire after an hour; others have no TTL.

### Related Files

`backend/tests/conftest.py`, `backend/app/chat_runs/event_log.py`, `backend/tests/test_chat_runs.py`

### Date

2026-12-18

## Issue

Echoed evidence object saved as an empty answer

### Symptoms

With the `ollama_llama_evidence_echo` stream fixture (prose, then an `Evidence:` JSON array, no delimiter), the saved answer was empty although the user watched a full streamed answer.

### Root Cause

`_parse_synthesis_response` took the first JSON object in the output as the answer envelope. The first object was an echoed evidence item (`id`, `source_name`, `snippet`) with no `answer` key, so the answer became `""`.

### Solution

The envelope check now requires an `answer` key (`backend/app/agents/synthesis.py`). Otherwise parsing falls through to the prose path, which strips the echoed evidence.

### Verification

`test_synthesis_streaming.py::TestParseEvidenceEchoWithoutMarker`, `test_stream_fixtures.py` (9 tests).

### Related Files

`backend/app/agents/synthesis.py`, `backend/tests/fixtures/llm_streams/`

### Date

2026-12-18

## Issue

qwen3.5 streamed `has_sufficient_evidence` and every such answer showed "Revised"

### Symptoms

In the browser on :3100, an insufficient-evidence answer from `qwen3.5` on Ollama showed `**has_sufficient_evidence:** false` while streaming, then the saved answer dropped it and the message showed "Revised after verification" with verification off.

### Root Cause

The model wrote the metadata field as a prose line before `___CITATIONS_JSON___`. The stream filter only cut at the delimiter, while `_clean_answer_text` drops meta lines from the saved answer. The texts differed, so `done.answer_revised` was true.

### Investigation

Rebuilt the streamed text from the dev Redis run log (`chat:run:<id>` on 6380) and diffed it against the saved row. The only difference was the meta line.

### Solution

- `_is_meta_line` is shared by `_clean_answer_text` and the new `_withhold_meta_lines`, which cuts streamed prose at the first meta line and holds back an unfinished last line that could still become one.
- The saved-message note reads "Revised after streaming", because redaction and cleanup also set `answer_revised`.

### Verification

`test_synthesis_streaming.py::TestInvokeLlmStreamingMetaFieldLine` (3 tests). Live rerun of an insufficient-evidence question: no meta line on screen, streamed and saved text equal after whitespace normalization, no "Revised" note.

### Related Files

`backend/app/agents/synthesis.py`, `frontend/src/components/chat/message-bubble.tsx`

### Date

2026-12-18

## Issue

Failed turn showed the error three times, and Retry dropped the question

### Symptoms

- A provider failure showed "Failed before the answer completed" with Retry, an extra assistant bubble with the error text, and the error banner.
- After Retry or Regenerate completed, the user's question disappeared from the transcript until reload.

### Root Cause

- `LiveAssistantBubble` still rendered `error` from before STREAM-004, when no failed row was kept.
- Regenerate and edit remove the user row from in-memory history before sending. `consumeRun` set `skipUser` for them, so `done` never appended it back. A full session refetch after `done` used to hide this; STREAM-010 removed the refetch.

### Solution

- `LiveAssistantBubble` no longer renders errors. The failed row and the input banner cover it.
- `skipUser` is true only for `resumeRun`, where the user row is on screen. Regenerate and edit re-append the user row with its server id, and `appendTurnMessages` dedups by id.

### Verification

Browser on :3100: `nomic-embed-text` (embedding-only) produced one failed row with Retry; Retry with `qwen3.5` saved a completed answer and kept the question once. `chat-turn.test.ts` covers the dedup rules.

### Related Files

`frontend/src/components/chat/live-assistant-bubble.tsx`, `frontend/src/hooks/use-chat-stream.ts`, `frontend/src/lib/chat-turn.ts`

### Date

2026-12-18

## Issue

Property tests found a source-key collision and a partial-delimiter stream leak

### Symptoms

- Two different source-code files could share one `source_key` and point ID: `repo='acme/api|v2', path='src/x.py'` and `repo='acme/api', path='v2|src/x.py'` both gave `github|acme/api|v2|src/x.py`. The zip upload takes `repo_name` as free text, so the second ingest would overwrite the first.
- When the provider split `___CITATIONS_JSON___` across chunks, the live answer stream ended with the partial marker, for example `Restart the payment worker.\n___CIT`.

### Root Cause

- `build_source_key` joined provider, repo and path with `|` without escaping or rejecting it.
- `_invoke_llm_streaming` streamed everything before a complete marker. The marker cannot be recognised until its last characters arrive, so earlier fragments were already sent.

### Investigation

Hypothesis properties: distinct inputs give distinct keys; streamed text is the same for any chunk split. The stream property shrank to answer `'00000'` with a cut after `\n_`. Both bugs reproduced with one direct call before any fix.

### Solution

- `SOURCE_KEY_SEPARATOR` and `validate_source_key_component` in `backend/app/indexing/source_identity.py`. `build_source_key` raises `ValueError` for `|` in `repo` or `repo_provider`; the ingest endpoints return 422 before creating a job.
- `_hold_back_partial_marker` in `backend/app/agents/synthesis.py` withholds a trailing marker prefix or trailing underscores while plain text streams. The final flush (`final=True`) releases it.

### Verification

`backend/tests/properties/` (15 properties; `HYPOTHESIS_PROFILE=deep` ran 2,000 examples each with no failures), `tests/test_api_ingest.py::TestIngestSourceCodeRepoName`, `tests/test_source_code_git_ingest.py::TestIngestSourceCodeGit::test_rejects_separator_in_repo_name`. Backend suite 1053 passed, 8 skipped.

### Prevention

Write a property for any function that builds an identity or must give the same result for any chunking. Add it to the factory `PROPERTY` contract row.

### Related files

`backend/app/indexing/source_identity.py`, `backend/app/api/ingest.py`, `backend/app/agents/synthesis.py`, `backend/tests/properties/`

### Date

2026-12-15

## Issue

Synthesis JSON wrapper leaked into streamed assistant output

### Symptoms

- Chat UI displayed raw JSON such as `{"answer": "...", "citation_ids": [...]}` instead of natural-language output.
- Local model sessions showed token-by-token JSON wrappers in the stream.

### Root Cause

Some local models returned non-streaming JSON response format during streaming. The stream pipeline forwarded raw chunks without filtering JSON-wrapper patterns.

### Investigation

- Reproduced with local model runs.
- Traced behavior through synthesis streaming path and frontend rendering normalization.
- Verified mismatch between expected delimiter format and actual model output.

### Solution

- Added synthesis stream format detection and JSON wrapper filtering in backend synthesis streaming logic.
- Added frontend defense to normalize assistant answers when loading/rendering history.

### Verification

- Added/updated backend synthesis streaming tests.
- Confirmed streamed UI output renders answer text instead of raw JSON payload.

### Prevention

- Keep backend stream filtering tests in regression suite.
- Keep frontend normalization in place as defense-in-depth for legacy/stale records.

### Related Files

- `backend/app/agents/synthesis.py`
- `backend/tests/test_synthesis_streaming.py`
- `frontend/src/lib/assistant-answer.ts`

### Date

2026-06-04

## Issue

Connector sync time arithmetic failures from naive vs aware datetimes

### Symptoms

- Connector status calculations failed intermittently.
- Time delta operations raised runtime errors in sync/status code paths.

### Root Cause

Provider timestamps included timezone-aware values while stored DB values and app arithmetic in multiple places used naive UTC semantics.

### Investigation

- Traced connector status and sync log math through connector API and helper layers.
- Identified mixed timezone handling in provider payload parsing and DB interactions.

### Solution

- Normalized provider timestamps to project-consistent naive UTC for comparisons/storage.
- Reinforced connector implementation guidance to normalize datetimes before arithmetic.

### Verification

- Re-ran connector status/sync flows and related tests for datetime handling.

### Prevention

- Apply normalization rules in new connector syncers and delta helpers.
- Keep datetime consistency checks in connector reviews.

### Related Files

- `backend/app/api/connectors.py`
- `backend/app/connectors/delta.py`
- `docs/CONNECTOR_EXTENSION.md`

### Date

2026-07-14

## Issue

Unsigned connector OAuth state and permissive webhook secret handling

### Symptoms

- OAuth callback binding could be tampered to wrong tenant context.
- Webhook handlers accepted insecure paths when secrets were missing in non-local environments.

### Root Cause

- OAuth state trusted client-controlled payloads without signed integrity/expiry.
- Webhook signature enforcement did not fail closed outside local mode when secret config was absent.

### Investigation

- Reviewed connector OAuth authorize/callback flow.
- Reviewed webhook verification branches under different environment settings.
- Mapped behavior to STAB-001 and STAB-002 hardening acceptance criteria.

### Solution

- Enforced signed, expiring OAuth state and authenticated authorize flow.
- Enforced fail-closed webhook verification in non-local environments.

### Verification

- Added/updated focused tests for forged/expired state and webhook signature/secret scenarios.

### Prevention

- Do not reintroduce unsigned JSON OAuth state.
- Keep provider webhook verification behavior consistent across connectors.

### Related Files

- `backend/app/api/connectors.py`
- `backend/tests/test_connectors_oauth.py`
- `backend/tests/test_webhooks.py`
- `docs/CONNECTOR_EXTENSION.md`

### Date

2026-08-06

## Issue

Weak tenant-KB evidence had no bounded external fallback

### Symptoms

- Deep agent modes exhausted configured retrieval passes and proceeded to synthesis with weak evidence.
- Strict policy and general research paths needed different external-evidence behavior.

### Root Cause

- The graph routed `grade` directly to synthesis after the final retrieval pass.
- No provider adapter normalized external evidence into the existing chunk and citation contracts.

### Investigation

- Traced grade routing, graph error boundaries, synthesis citation mapping, SSE metadata, and frontend citation rendering.
- Reused the existing PII redactor and `httpx` dependency.

### Solution

- Added one opt-in Tavily search after weak graded evidence reaches the bounded retrieval limit; authentication uses
  `Authorization: Bearer <key>` and never places the key in the JSON body.
- Excluded strict policy mode, sent no chat history, accepted HTTPS snippets only, and did not fetch returned pages.
- Normalized external evidence as `web_search`, marked it untrusted, and kept synthesis as the final answer generator.
- Provider failures, malformed payloads, and empty results retain KB chunks and set degradation metadata without a graph error.

### Verification

- `47 passed` across focused web-search, grade, synthesis-streaming, chat SSE, and research-mode backend tests.
- Frontend TypeScript check passed; Vitest reported `21 passed`.
- IDE lint diagnostics reported no errors in edited source and test files.

### Prevention

- Keep external search disabled by default and bounded to one post-grade invocation.
- Never permit strict policy mode or unredacted chat history to enter an external provider request.
- Keep backend/frontend citation unions and SSE metadata synchronized.

### Related Files

- `backend/app/agents/web_search.py`
- `backend/app/agents/grade_evidence.py`
- `backend/app/agents/graph.py`
- `backend/tests/test_web_search.py`
- `docs/AGENT_MODES.md`

### Date

2026-08-06

## Issue

Synthesis JSON extraction failed when answer text contained fenced code

### Symptoms

- Streaming JSON responses produced an empty answer when the `answer` string contained a Markdown fenced code block.

### Root Cause

- `_extract_json()` treated any fenced block inside the response as the outer JSON wrapper, including code fences embedded in JSON strings.
- Its brace matching also counted braces inside JSON strings.

### Solution

- Restrict wrapper extraction to an explicit `json` fence that appears before the outer object.
- Use quote- and escape-aware balanced-brace scanning to isolate the outer JSON object.

### Verification

- Run the focused synthesis streaming regression test covering fenced code inside the `answer` string.

### Prevention

- Keep JSON extraction tests for explicit JSON wrappers, embedded code fences, and braces inside escaped JSON strings.

### Related Files

- `backend/app/agents/synthesis.py`
- `backend/tests/test_synthesis_streaming.py`

### Date

2026-08-06

---

## Issue

Delete-before-upsert vector gap during connector re-index

### Symptoms

- Updated SharePoint/Teams/OneNote content could briefly disappear from retrieval mid-sync.
- Re-ingesting a source generated new random Qdrant point IDs every run.

### Root Cause

`upsert_chunks()` deleted all points for a source before inserting replacements with random UUID point IDs.

### Solution

- Versioned upsert with stable chunk point IDs and `source_revision` cleanup.
- Tenant `index_fingerprint` + Alembic migration.
- Optional CocoIndex pilot behind `COCOINDEX_PILOT_ENABLED`.

### Verification

- `pytest tests/test_indexing_versioned.py tests/test_sharepoint_syncer.py -v`

### Related Files

- `backend/app/indexing/versioned_upsert.py`
- `docs/architecture/ADR-0003-microsoft-graph-connectors.md`

### Date

2026-08-06

---

## Issue

CocoIndex pilot flag was an import stub (no isolated collection write)

### Symptoms

- `COCOINDEX_PILOT_ENABLED=true` imported `cocoindex` then wrote only to the main Qdrant collection.
- `COCOINDEX_PILOT_COLLECTION` was unused; SharePoint drive documents bypassed `index_canonical_record` and dropped Graph `source_updated_at`.

### Root Cause

M365-1 shipped a feature-flag scaffold without dual-write/shadow collection implementation; roadmap marked pilot “done” before staging go/no-go existed.

### Solution

- Dual-write shadow pilot to `COCOINDEX_PILOT_COLLECTION` with `COCOINDEX_PILOT_STRICT`.
- Parameterized `upsert_chunks_versioned(collection_name=...)` + `ensure_collection(collection_name=...)`.
- SharePoint documents extract text → `CanonicalSourceRecord` with `source_updated_at`.
- Go/no-go harness/doc under `docs/indexing/COCOINDEX_PILOT_GONOGO.md`.

### Verification

- `pytest tests/test_indexing_versioned.py tests/test_cocoindex_pilot.py tests/test_cocoindex_pilot_eval.py tests/test_sharepoint_syncer.py -v`
- `python scripts/run_cocoindex_pilot_eval.py --mode contract`

### Prevention

- Do not mark indexing pilots done without a used collection name, dual-write tests, and a go/no-go artifact path.
- Keep production `COCOINDEX_PILOT_ENABLED=false` until staging GO is signed.

### Related Files

- `backend/app/indexing/cocoindex_pilot.py`
- `backend/app/indexing/pilot_eval.py`
- `docs/indexing/COCOINDEX_PILOT_GONOGO.md`

### Date

2026-08-13

## Issue

Dashboard startup issued duplicate tenant, project, and model requests

### Symptoms

- Sidebar, persona settings, and chat model picker independently fetched overlapping bootstrap data.
- Hidden dashboard tabs continued polling local LLM health.

### Root Cause

Client components owned parallel bootstrap effects without a shared cache or visibility guard.

### Solution

- Added a stale in-memory promise cache and dashboard bootstrap provider for tenants, selected-tenant projects, and models.
- Persisted the selected tenant, project, and scope in session storage.
- Paused local-health polling while the document is hidden and added production standalone Docker output plus bundle-budget CI gating.

### Verification

- Unit coverage covers cache concurrency, staleness, invalidation, and failures.
- The Playwright chat perf suite mocks `/api/chat` SSE and checks streamed output plus performance marks.

### Prevention

- Dashboard consumers must use `useDashboardBootstrapContext()` for shared bootstrap resources.
- Background interval callbacks must check document visibility before issuing requests.

### Related Files

- `frontend/src/lib/bootstrap-cache.ts`
- `frontend/src/hooks/use-dashboard-bootstrap.ts`
- `frontend/src/providers/dashboard-bootstrap-provider.tsx`
- `frontend/scripts/check-bundle-budget.mjs`

### Date

2026-08-14

---

## Issue

Local production adoption was blocked by registry policy and Alembic's revision-column limit

### Symptoms

- Docker pulls returned a Zscaler block page after certificate trust was repaired.
- The backend repeatedly failed before binding because Alembic could not store `0003_chat_messages_session_cursor_index`.
- Old reload-based development processes retained ports 8000 and 3000 during handover.

### Root Cause

- Installing the Zscaler root certificate fixed TLS trust but did not allow Docker registry blob URLs through policy.
- Alembic creates `alembic_version.version_num` as `VARCHAR(32)` by default; the descriptive revision ID is longer.
- Uvicorn's reload parent survived a child-process kill and continued owning the listening socket.

### Solution

- Run cached, pinned PostgreSQL/Qdrant/Redis images with `pull_policy: never`; publish immutable native app releases managed by `launchd`.
- Create or widen `alembic_version.version_num` to `VARCHAR(128)` before migrations.
- Unload launch agents, terminate both reload parent and child, wait for port release, then bootstrap production agents.

### Verification

- Alembic reached `0004_briefing_tables`.
- Authenticated API login returned two authorized tenants.
- Browser login reached `/dashboard` with no material HTTP failures.
- Restart verification preserved 12 tenants, 11 users, 751 vectors, and 82 uploaded files.

### Prevention

- Treat certificate trust and Zscaler URL policy as separate Docker diagnostics.
- Keep migration revision storage at 128 characters.
- Do not run development reload servers alongside the production launch agents.

### Related Files

- `backend/alembic/env.py`
- `docker-compose.infra-prod.yml`
- `scripts/install-prod-services.sh`
- `scripts/verify-prod.sh`
- `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`

### Date

2026-08-14

## Issue

Celery GitHub sync returns `403 Forbidden` under Cursor agent proxy

### Symptoms

- `POST /api/connectors/instances/{id}/sync` completes with `completed_with_errors`
- Error: `{repo}: 403 Forbidden`, `items_synced=0`
- Direct `httpx` / `gh api` from the same machine succeeds against the same private repo

### Root Cause

Celery workers started from Cursor agent shells inherit `HTTP_PROXY`/`HTTPS_PROXY` pointing at `127.0.0.1:63535` (sandbox proxy). GitHub API calls through that proxy fail with ProxyError/`403 Forbidden`.

### Investigation

- Compared `ps eww` env on celery PIDs vs interactive shell
- In-process `GitHubSyncer.sync()` without proxy synced issues successfully

### Solution

- Restart celery with proxies cleared, e.g. `env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY NO_PROXY='*' celery -A app.celery_app worker ...`
- Or run sync in-process for local verification

### Verification

- Proxy-free in-process sync indexed `jeevan-vj/contexto-gh-integration-test` issues
- Webhook → automation + chat cited `github_issue` for issue #3

### Prevention

- When debugging connector 403s locally, inspect celery process env for Cursor proxy vars first

### Related Files

- `backend/app/connectors/syncers/github.py`
- `backend/app/background/tasks/connector_sync.py`

### Date

2026-08-13

## Issue

Local models echo synthesis EVIDENCE JSON into chat answers

### Symptoms

- Chat bubble showed a normal prose answer, then an `Evidence:` section with a raw JSON array of chunks (`id`, `source_name`, `snippet`, `source_url`).
- Reproduced with Ollama `llama3.2` on project overview questions.

### Root Cause

Synthesis injects retrieved chunks as `json.dumps(evidence)` in the prompt. Small local models ignore the streaming delimiter format and paste that EVIDENCE block back into the plain-text answer. Stream tokens went to the UI before `_clean_answer_text` ran on the persisted final answer; frontend history also kept the streamed text.

### Investigation

- Matched on-screen JSON fields to `_build_evidence_with_ids` / prompt EVIDENCE payload.
- Confirmed existing JSON-wrapper filter only handled `{"answer":...}`, not trailing evidence arrays.

### Solution

- Added `_strip_echoed_evidence_suffix` and applied it in `_clean_answer_text` and stream delta filtering (`_user_visible_stream_prefix`).
- Strengthened synthesis prompts to forbid echoing EVIDENCE JSON.
- Extended frontend `normalizeAssistantAnswer` / `stripEchoedEvidence` for live stream + history defense.

### Verification

- `pytest tests/test_synthesis_streaming.py -v` (15 passed)
- `npm test -- src/lib/assistant-answer.test.ts` (6 passed)

### Prevention

- Keep evidence-echo cases in `test_synthesis_streaming.py` and `assistant-answer.test.ts`.
- Prefer stronger models for synthesis when local models keep drifting from output format.

### Related Files

- `backend/app/agents/synthesis.py`
- `backend/tests/test_synthesis_streaming.py`
- `frontend/src/lib/assistant-answer.ts`
- `frontend/src/lib/assistant-answer.test.ts`

### Date

2026-08-13

---

## Issue

Hybrid collection create failed: `qm.modifier` AttributeError

### Symptoms

- `TestCollectionHybridSetup::test_creates_hybrid_collection_when_enabled` failed with:
  `AttributeError: module 'qdrant_client.http.models.models' has no attribute 'modifier'. Did you mean: 'Modifier'?`
- Hybrid collection creation path would crash at runtime the same way.

### Root Cause

Typo in `collections.py`: `qm.modifier.IDF` (lowercase) instead of enum `qm.Modifier.IDF`.

### Solution

Corrected to `qm.Modifier.IDF` (same as `scripts/migrate_hybrid.py`).

### Verification

- `pytest tests/test_hybrid_search.py -v` — all passed

### Prevention

- Prefer importing `Modifier` explicitly (`from qdrant_client.http.models import Modifier`) if this recurs.
- Keep hybrid collection create covered by unit tests.

### Related Files

- `backend/app/vectordb/collections.py`
- `backend/tests/test_hybrid_search.py`

### Date

2026-08-13

## Issue

Document path traversal and zip slip on local storage / source-code ingest

### Symptoms

- `GET /api/documents/{tenant}/{project}/{filename}` could resolve `..` / URL-encoded parent segments outside the tenant/project upload root.
- `POST /api/ingest/source-code` used `ZipFile.extractall` without validating member paths (absolute / `../` zip slip).
- Upload filenames with `..` could escape the project storage directory on save.

### Root Cause

Local storage joined user-controlled paths without resolve + `is_relative_to` containment. Zip extract trusted archive member names.

### Investigation

- STAB-006 backlog acceptance criteria; confirmed naive join and `extractall` in `local.py` / `ingest.py`.

### Solution

- Added `app/storage/path_safety.py` (`sanitize_storage_relative_path`, `resolve_under_root`, `safe_extractall`).
- Wired containment into `LocalStorage`, document serve (`400` on unsafe paths), and source-code zip ingest.

### Verification

- `pytest tests/test_documents.py tests/test_api_ingest.py::TestIngestSourceCodeZipSlip tests/test_api_ingest.py::TestIngestDocumentPathTraversal -v`

### Prevention

- Keep all user-controlled storage paths going through `resolve_under_root`.
- Never call `ZipFile.extractall` without `safe_extractall` (or equivalent member checks).

### Related Files

- `backend/app/storage/path_safety.py`
- `backend/app/storage/local.py`
- `backend/app/api/documents.py`
- `backend/app/api/ingest.py`
- `backend/tests/test_documents.py`
- `backend/tests/test_api_ingest.py`

### Date

2026-08-13

## Issue

Synthesis mashed trusted policy with untrusted corpus in one prompt (prompt-injection risk)

### Symptoms

- User question, KB evidence, attachments, history, and system instructions were a single string / HumanMessage.
- Only `web_search` evidence was labeled untrusted; KB chunks and attachments were elevated as trusted “VALID EVIDENCE”.
- No regression tests for direct/indirect injection placement.

### Root Cause

Prompt construction optimized for grounding/format, not instruction hierarchy. Soft “ignore web_search commands” text cannot compensate for role collapse.

### Investigation

- Audited `gatekeeper.py`, `guardrails.py`, and `synthesis.py` prompt builders / invoke paths.
- Confirmed adjacent defenses (tenant filters, citation ID whitelist, PII redaction) do not block instruction hijack.

### Solution

- Split synthesis into `SystemMessage` (trusted policy) + `HumanMessage` (question / history / evidence / attachments / persona).
- Generalized untrusted-data rules to all evidence, attachments, and conversation history; mark every evidence item `untrusted: true`.
- Rewrote attachment handling so files are untrusted context data, not policy override.
- Added `backend/tests/test_prompt_injection_guards.py` (roadmap P7).

### Verification

- `pytest tests/test_prompt_injection_guards.py tests/test_synthesis_persona.py tests/test_synthesis_streaming.py tests/test_persona.py -v` → 28 passed.

### Prevention

- Do not mash trusted policy into HumanMessage content.
- Keep planner/grade/verify/query-expansion SystemMessage splits as a follow-up slice.
- Gatekeeper denylist / output instruction-leak scrub remain out of this slice.

### Related Files

- `backend/app/agents/synthesis.py`
- `backend/app/rag/persona.py`
- `backend/tests/test_prompt_injection_guards.py`
- `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md` (P7)

### Date

2026-08-13

## Issue

Chat streaming re-rendered the full transcript/composer on every token frame

### Symptoms

- Typing lagged while answers streamed.
- Long sessions got progressively jankier.
- Historical markdown appeared to re-parse during live streams.
- Post-send `refreshCurrentSession()` transferred the entire transcript after every turn.

### Root Cause

`ChatInterface` subscribed to live `answer` state together with the full message list and composer. `MessageBubble` memoization was defeated by unstable callbacks. `normalizeAssistantAnswer` + full `ReactMarkdown` ran on the growing answer each frame. SSE citations/agent steps each triggered separate setState. Session detail always embedded all messages.

### Investigation

Read-only audit of `use-chat-stream.ts`, `chat-interface.tsx`, `streaming-text.tsx`, session APIs; React render coupling confirmed from source.

### Solution

- Scoped Zustand stream stores (`main`/`thread`) + unified rAF flush for tokens/citations/status/steps.
- Isolated `LiveAssistantBubble`; shell uses `reactive: "shell"`.
- Incremental markdown (immutable completed blocks + plain-text tail); normalize at done/history only.
- Coalesced pinned scroll via `usePinnedScroll` (no smooth scroll while streaming).
- Persist-before-done SSE metadata with message IDs; optimistic session append; `GET /api/sessions/{id}/messages` cursor pagination + index.
- Windowed transcript (≤80 mounted rows) with `content-visibility` (TanStack Virtual blocked by npm 403).
- Dashboard bootstrap cache, production standalone Docker/Next, CI bundle budget gate.

### Verification

- Frontend: `npm run test` (54), `npx tsc --noEmit`, `npm run build`, `node scripts/check-bundle-budget.mjs` → 174.2 KB gzip / 200 KB.
- Backend: `pytest tests/test_api_sessions.py tests/test_api_chat.py -q` → 23 passed.
- Playwright chat-perf suite present but browsers could not install in this environment (Zscaler/CDN block).

### Prevention

- Never subscribe transcript/composer to per-token answer state.
- Keep metadata on the same rAF flush as tokens.
- Prefer done-payload IDs over full-session refresh on the send hot path.
- Keep dashboard first-load JS under `performance-budgets.json`.
- Do not use a broad `.gitignore` rule of `lib/` — it hides `frontend/src/lib/**`. Prefer `/lib/` for root Python packaging only.

### Related Files

- `frontend/src/hooks/use-chat-stream.ts`
- `frontend/src/stores/chat-stream-store.ts`
- `frontend/src/components/chat/chat-interface.tsx`
- `frontend/src/components/chat/live-assistant-bubble.tsx`
- `frontend/src/components/chat/chat-transcript.tsx`
- `backend/app/api/chat.py`
- `backend/app/api/sessions.py`
- `.gitignore` (`lib/` → `/lib/`)
- `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md` (FP1–FP7)

### Date

2026-08-14

## Issue

Dashboard hydration mismatch after sessionStorage tenant persistence

### Symptoms

- Next.js recoverable error: server text did not match client on `/dashboard`.
- Overlay pointed at `chat-history.tsx` ("No chat history yet") and `disabled=""` vs `disabled={false}` on Create project.

### Root Cause

`useTenantContext` read `sessionStorage` during Zustand store initialization. SSR always got `tenantId: null`; the browser restored a stored tenant before the first client render, so ChatHistory / ContextSelector trees diverged.

### Solution

- Initialize tenant context with SSR-safe defaults (`tenantId/projectId` null, `scopeMode: scoped`, `hydrated: false`).
- Restore sessionStorage only in a post-mount `hydrateFromStorage()` via `TenantHydrator`.
- Gate auto-select and chat-history fetches on `hydrated`.

### Verification

- `npm run test -- --run src/hooks/use-tenant-context.test.ts` → 2 passed
- `npx tsc --noEmit` → passed

### Prevention

- Never read `window` / `sessionStorage` during module or store init for values rendered on the first paint.
- Persist client preferences after mount; keep first render identical to SSR.

### Related Files

- `frontend/src/hooks/use-tenant-context.ts`
- `frontend/src/components/layout/tenant-hydrator.tsx`
- `frontend/src/components/layout/chat-history.tsx`
- `frontend/src/components/layout/context-selector.tsx`
- `frontend/src/app/dashboard/layout.tsx`

### Date

2026-08-14

## Issue

Clicking a previous chat left the main pane on the empty “What can I help with?” landing

### Symptoms

- Sidebar chat row looked selected/hovered, but transcript never appeared.
- Network showed `GET /api/sessions/{id}` → 200, then `GET /api/sessions/{id}/messages?limit=50` → 404.

### Root Cause

Chat perf work made `selectSession` require the new cursor pagination route. The running uvicorn worker never registered `/api/sessions/{session_id}/messages` (stale `--reload` process; OpenAPI only listed the thread sub-route). `listSessionMessages` threw, `selectSession` aborted without setting `currentSession`, and the UI stayed on the empty landing. Hover styles made the row look “selected.”

### Solution

- Restarted backend so `list_session_messages` is live.
- `selectSession` now falls back to `getChatSession` detail messages if pagination fails.
- Transcript `loadHistory` effect also watches `currentSession.messages` (thread close stays on session id only).

### Verification

- After restart: OpenAPI includes `/api/sessions/{session_id}/messages`; session 53 returned 2 messages.
- `npm run test -- --run src/hooks/use-chat-session-store.test.ts` → 2 passed

### Prevention

- After adding FastAPI routes, confirm OpenAPI/`/docs` lists them (do not trust a hung reload).
- Keep detail-message fallback so a missing pagination route cannot blank history.

### Related Files

- `backend/app/api/sessions.py`
- `frontend/src/hooks/use-chat-session-store.ts`
- `frontend/src/components/chat/chat-interface.tsx`
- `frontend/src/lib/api-client.ts`

### Date

2026-08-14

## Issue

MCP write path needed for Cursor-driven knowledge capture without trusting client file paths

### Symptoms

- Cursor could query Contexto via MCP (`search_knowledge` / `ask_contexto`) but could not persist extracted PDF/Word knowledge back into the tenant memory.
- Ad-hoc workarounds (local path args, URL fetch) would break under stdio MCP and create SSRF / filesystem trust issues.

### Root Cause

MCP server was read-only. Auth was tenant allowlisting only (no curator RBAC, no project-scoped key binding on writes).

### Investigation

- Confirmed stdio-only Cursor transport (`.cursor/mcp.json`) — client paths are not server-visible.
- REST ingest already parses PDF/DOCX; connectors already use `_ingest_text` → `upsert_chunks`.
- API keys carry `user_id` + optional `project_id` suitable for curator checks via `load_tenant_roles`.

### Solution

- Added shared `ingest_text_content` and synchronous `run_text_ingest_job`.
- Added MCP tool `ingest_text` (Markdown/plain text only) with always-on API key + curator/admin requirement.
- Extended `authorize_mcp` for project-scoped keys and ingest RBAC; hardened tenant resource listing when auth is on.

### Verification

- `pytest tests/test_mcp_ingest.py tests/test_mcp_auth.py tests/test_mcp_server.py tests/test_connectors_syncers.py`

### Prevention

- Do not add client `file_path` / URL-fetch MCP ingest without a separate security slice.
- Keep connector and MCP text ingest on the shared helper so identity/upsert semantics cannot drift.

### Related Files

- `backend/app/mcp_server.py`
- `backend/app/mcp/auth.py`
- `backend/app/ingestion/text.py`
- `backend/app/ingestion/text_job.py`
- `backend/app/connectors/syncers/base.py`
- `docs/AIR_GAPPED_DEPLOYMENT.md`

### Date

2026-08-14

---

## Issue

Connector activity timestamps/actors never reached Qdrant filters (blocked personal briefings)

### Symptoms

- Recency ranking used sync wall-clock instead of provider event time.
- Personal activity queries could not filter by assignee/author/user.
- Slack source names were unstable and permalinks were placeholders.

### Root Cause

`BaseSyncer._ingest_text` omitted `source_updated_at`; delta ledger stored times separately. Actor fields lived only in nested metadata, which vector search did not filter.

### Solution

- Forward `source_updated_at` through ingest helpers.
- Promote `actor_*` / `assignee_*` to top-level Qdrant payload.
- Add time/actor filters and `scroll_activity_chunks`.
- Ingest GitHub commits; stabilize Slack thread IDs/permalinks.

### Verification

- `pytest tests/test_connector_activity_metadata.py tests/test_briefing_evidence.py`

### Prevention

- Keep BRIEF activity invariants in `docs/CONNECTOR_EXTENSION.md`.
- New syncers must pass provider timestamps and actor IDs.

### Related Files

- `backend/app/connectors/syncers/base.py`
- `backend/app/connectors/syncers/jira.py`
- `backend/app/connectors/syncers/github.py`
- `backend/app/connectors/syncers/slack.py`
- `backend/app/indexing/versioned_upsert.py`
- `backend/app/vectordb/search.py`
- `docs/SCHEDULED_BRIEFINGS_SPEC.md`

### Date

2026-08-14

## Issue

Postgres LLM KG is not an incident context graph (removed 2026-12-21, ADR-0009)

### Symptoms

- `RAG_KG_ENABLED` extracts generic entities with an LLM and BFS-matches names.
- It does not model Jira issue identity, approved resolutions, or temporal status.

### Root Cause

The `kg_*` tables were built as an optional extractive overlay, not a rebuildable typed projection.

### Solution

- Keep `RAG_KG_ENABLED` unchanged. (Superseded 2026-12-21: ADR-0009 removed the Postgres KG and the flag.)
- Add `RAG_CONTEXT_GRAPH_ENABLED` + Neo4j Community projection for `jira_issue` and approved `resolved_incident` only.
- Follow-on (2026-08-16): also project `github_issue` / `github_pr` / issue-keyed documents; attach `source_code` evidence; close facts on delete; chat draft/approve writes `IncidentResolution`. Live Neo4j image pull remains Zscaler-blocked.
- Citations remain Qdrant chunk IDs; graph unavailability degrades to vector retrieval.

### Verification

- Focused context-graph, incident-memory, and production-deployment contract tests.

### Prevention

- Do not migrate `kg_*` into Neo4j or generate Cypher from the model.
- Rebuild the graph after restore so it cannot be newer than Postgres/Qdrant.

### Related Files

- `backend/app/context_graph/`
- `docs/architecture/ADR-0004-context-graph-projection.md`
- `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`

### Date

2026-08-16

---

## Issue

Development compose shared production ports and volumes

### Symptoms

- Daily `launchd` instance already bound `127.0.0.1:3000` / `:8000`.
- `docker-compose.dev.yml` published `:5432`, `:6333`, `:6379` and used project-default volume names that resolve to `contexto_postgres_data` / `contexto_qdrant_data`.
- `./scripts/deploy-prod.sh` stopped `docker-compose.dev.yml` on every publish.
- Checkout `.env` with `DATABASE_URL=...5432` would migrate or ingest against production data.

### Root Cause

The first local-prod adoption reused the existing development volumes. Isolation was never added afterward, so “start local” and “daily instance” were the same runtime.

### Solution

- Compose project `contexto-dev` with explicit `contexto_dev_*` volumes and ports `5433` / `6334` / `6380` / `7688`.
- App ports `8100` / `3100`. `scripts/dev-common.sh` overrides infra URLs after sourcing `.env`.
- Remove `docker-compose.dev.yml down` from `deploy-prod.sh`.
- Keep the application tier on `launchd`; Zscaler still blocks Docker Hub app-base-image pulls.

### Verification

- `pytest backend/tests/test_production_deployment_contract.py -v`
- Daily instance health on `:8000` / `:3000` after isolated compose start.

### Prevention

- Do not bind development compose to `:5432` / `:6333` / `:3000` / `:8000`.
- Do not `docker compose down -v` against `contexto_*_data`.

### Related Files

- `docker-compose.dev.yml`
- `scripts/dev-common.sh`
- `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`

### Date

2026-08-25

---

## Issue

Neo4j was declared in Compose but never started

### Symptoms

- Isolated `start_dev_infra` brought up Postgres/Qdrant/Redis only.
- No `contexto-local/neo4j:5.26` image, no `contexto_neo4j_data` volume, Bolt `:7687` / `:7688` closed.
- Checkout `.env` used `CONTEXT_GRAPH_STORE=memory` while `RAG_CONTEXT_GRAPH_ENABLED=true`.
- First prod container start crash-looped: `Unrecognized setting. No declared setting with name: DATABASE`.

### Root Cause

Start/deploy scripts never tagged or started Neo4j because the image had not been cached. The Neo4j Docker entrypoint maps every `NEO4J_*` env var onto `neo4j.conf`. Mounting the app env file injected `NEO4J_DATABASE` / `NEO4J_URI`.

### Solution

- Pin `contexto-local/neo4j:5.26` from `neo4j:5.26.0-community` or `public.ecr.aws/docker/library/neo4j:5.26.0-community` (ECR works when Docker Hub blobs are denied).
- `start_dev_infra` starts neo4j on `:7688` and waits for HTTP 7474 inside the container.
- Daily infra Bolt `:7687` on `contexto_neo4j_data`; `RAG_CONTEXT_GRAPH_ENABLED=false`.
- Neo4j Compose service must not use the app `env_file`; pass only `NEO4J_AUTH` and heap size.

### Verification

- `pytest backend/tests/test_production_deployment_contract.py -v` → 13 passed
- `NEO4J_URI=bolt://127.0.0.1:7688 pytest backend/tests/test_neo4j_integration.py -m neo4j -v` → 1 passed
- Isolated `contexto-dev-neo4j-1` healthy on `:7688` / `:7475`
- Daily `contexto-infra-prod-neo4j-1` healthy on `:7687`; `GET /health` still `{"status":"ok"}`

### Prevention

- Do not pass Contexto app env keys into the Neo4j container.
- Keep the code default and first-create prod env off; enable the daily instance only after live A/B eval.

### Related Files

- `docker-compose.dev.yml`
- `docker-compose.infra-prod.yml`
- `scripts/dev-common.sh`
- `scripts/prod-common.sh`

### Date

2026-08-25

---

## Issue

Context graph was implemented but never proven on live Neo4j

### Symptoms

- A/B eval recorded `neo4j_live: false` and used `InMemoryContextGraphStore`.
- `GET /health` could not distinguish process-alive from Neo4j-down when the flag was on.
- Restore ignored rebuild failure (`|| true`).
- Rebuild of GitHub PRs dropped `source_code` file paths when citations were ID-only.

### Root Cause

Feature slices CG-1..5 shipped against an in-memory store while image pull was blocked. After Community 5.26 started, ops contracts were not updated.

### Solution

- Live A/B: `python backend/scripts/ab_eval_context_graph.py --live-neo4j`.
- `/health/live` + `/health/ready` (ready probes Neo4j directly when the flag is on; does not use the fail-soft null store). STAB-007 later expanded the same ready payload to Postgres/Qdrant/Redis/production config.
- Restore fail-closed when `RAG_CONTEXT_GRAPH_ENABLED=true`.
- Rebuild hydrates citation point IDs from Qdrant. `source_code` stays out of `SUPPORTED_SOURCE_TYPES`.

### Verification

- `pytest tests/test_neo4j_integration.py -m neo4j` against `bolt://127.0.0.1:7688` → 4 passed
- Live A/B: `neo4j_live: true`, `includes_prior_resolution: true`, recall_gain 3
- Isolated `GET http://127.0.0.1:8100/health/ready` → 200

### Prevention

- Do not enable the daily flag without `--live-neo4j` and `/health/ready`.
- Do not treat `get_context_graph_store()` as a readiness probe; it fail-softs to null.

### Related Files

- `backend/app/main.py`
- `backend/app/context_graph/rebuild.py`
- `backend/app/context_graph/ab_eval.py`
- `scripts/restore-prod.sh`
- `scripts/verify-prod.sh`

### Date

2026-08-26

## Issue

Sidebar "User Profile" did not sign out

### Symptoms

Daily UI showed a User Profile / settings control that did nothing. Engineers could not switch accounts. Workspace pickers showed "No workspaces" for the current JWT. `/login` existed but was undiscoverable from the dashboard.

### Root Cause

JWT lives in `localStorage` (`contexto_access_token`). `clearToken()` existed but no UI called it. The profile button had no `onClick`. Login also left the previous user's `sessionStorage` tenant/project ids in place.

### Solution

- Sidebar **Sign out** calls `signOut()`, resets tenant zustand, clears bootstrap cache, routes to `/login`.
- `setToken` / `signOut` clear workspace scope keys so a new login cannot inherit another user's tenant.

### Prevention

Keep a unit test that `signOut` and `setToken` drop `contexto.tenantId` / `contexto.projectId`.

### Related Files

- `frontend/src/lib/auth.ts`
- `frontend/src/components/layout/sidebar.tsx`
- `frontend/src/app/login/page.tsx`
- `frontend/src/hooks/use-tenant-context.ts`

### Date

2026-08-26

## Issue

Health banner treated “no re-index job” as missing search index

### Symptoms

Documents page showed “No re-index jobs found for this scope” after a successful ingest. Users thought Harbour Bank payments docs were not indexed. Chat already retrieved them.

### Root Cause

`_latest_reindex_check` warned when `ReindexJob` was empty. Re-index jobs only exist after an embedding-model change. Normal ingest writes Qdrant directly and never creates a `ReindexJob`.

### Solution

Empty re-index history is `ok`: ingest already wrote the search index. Banner still surfaces a failed or running re-index job.

### Related Files

- `backend/app/api/local_health.py`
- `backend/tests/test_local_health.py`

### Date

2026-08-26

## Issue

Context graph expanded only when the question already named an issue key

### Symptoms

- Neo4j traversal ignored `CONTEXT_GRAPH_MAX_HOPS` (`del max_hops`) and did not drop closed relationships.
- Root-cause and resolution structure never reached synthesis. The badge counted links. The prompt saw only chunk text.
- Slack, email, and runbooks linked to an incident only when the filename contained the key.
- A question such as "what fixed month-end settlement last time" with no key never entered the graph unless vector search had already returned that incident's chunk.

### Root Cause

CG-1..5 shipped a typed projection and a chunk-id expander. Ranking, the prompt, body identity, and the Neo4j walk were thinner than the in-memory store used in tests.

### Solution

- Clamp Neo4j hops to 1..5, filter `valid_to` on relationships and intermediate nodes, and keep the best path per chunk.
- Re-projection keeps the earlier `valid_from` on edges.
- Rank `RESOLVED_BY` plus `human_approved` first. Synthesis evidence gets `prior_resolution` and `graph_path`. Citations do not.
- Project `slack_message`, `email`, `teams_thread`, `confluence_page`, and `document` when the body names an issue key (max 5). Store `search_text` on `Incident`. A body link does not replace an existing ticket's `source_name`, `source_type`, or `status`.
- If the question has no issue key, seed up to 3 incidents with at least two distinctive token hits. An explicit key does not fuzzy-add others.
- Rebuild scrolls the body-linked source types. Daily `RAG_CONTEXT_GRAPH_ENABLED` stays false until a new `--live-neo4j` A/B.

### Verification

- Context-graph suite plus synthesis streaming: 56 passed, including body-link identity (`tests/test_context_graph_recall.py` and the existing context-graph suite, plus `tests/test_synthesis_streaming.py`).
- Live Neo4j A/B not re-run.

### Prevention

- Do not treat the in-memory store as proof of the Cypher walk. `traverse_evidence_cypher()` is the Neo4j contract.
- Do not copy graph path fields onto `Citation`.

### Related Files

- `backend/app/context_graph/schema.py`
- `backend/app/context_graph/search.py`
- `backend/app/context_graph/projection.py`
- `backend/app/agents/synthesis.py`
- `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`

### Date

2026-10-02

## Issue

Dashboard routes rendered without a session

### Symptoms

Opening `/dashboard` with an empty browser showed the chat shell. Expired API calls threw the raw response body, and the login form always said "Invalid credentials".

### Root Cause

The JWT lived only in `localStorage`, which Next middleware cannot read. `apiFetch` threw a generic `Error` with the response text. The login page ignored FastAPI `detail`.

### Solution

- `setToken` writes a `contexto_session` cookie. Middleware and the dashboard layout redirect to `/login?next=` when it is missing.
- `signOut` clears the JWT, workspace scope keys, and that cookie.
- `apiFetch` throws `ApiError`. HTTP 401 signs out and navigates to `/login`. HTTP 403 keeps the session and exposes `detail`.
- Login renders `detail` as text. HTML bodies become a status fallback. `next` must start with `/dashboard`.

### Prevention

Keep the vitest coverage for `apiFetch` 401/403, the session cookie, login error markup, and the dashboard redirect.

### Related Files

- `frontend/src/lib/api-client.ts`
- `frontend/src/lib/api-error.ts`
- `frontend/src/lib/auth.ts`
- `frontend/middleware.ts`
- `frontend/src/app/dashboard/layout.tsx`
- `frontend/src/app/login/page.tsx`

### Date

2026-10-20

## Issue

Saved chat answer became a verifier tombstone while the screen kept the raw stream

### Symptoms

- Harbour Bank sessions 79 and 82 showed a usable streamed answer, then `GET /api/sessions/{id}/messages` stored only `[Unsupported claim removed: I don't have enough information...]`.
- The bubble also showed `___CITATIONS_JSON` without the trailing underscores.
- Approving HB-9104 wrote the generic fix-plan template (`redeploy previous snapshot`) onto the context graph, not the approved steps.
- Root-cause cards copied raw markdown headings from citation snippets.

### Root Cause

llama3 often emits `CITATIONS_JSON` without the closing `___`. The parser missed that marker, treated the trailing JSON as the answer, and replaced an empty `answer` field with the insufficient-evidence sentence. The verifier then deleted that sentence and left only the tombstone. The UI built the bubble from streamed tokens and ignored the saved text. Projection read `mode_summary.fix_steps` ahead of the approved lists on the resolution chunk.

### Solution

- Treat `CITATIONS_JSON` with or without surrounding underscores as the delimiter in synthesis parsing, stream filtering, and `normalizeAssistantAnswer`.
- Keep the prose before the marker when the JSON `answer` is empty, and mark that answer as sufficient evidence.
- Do not append the tombstone when a claim does not match, when other lines remain, or when the claim is the insufficient-evidence refusal. A one-line false claim still becomes the tombstone.
- SSE `done` includes `answer`. The chat hook renders that text, so the bubble matches the saved message.
- Context-graph projection prefers non-empty `root_causes` / `fix_steps` on the chunk over `mode_summary`.
- Root-cause hypotheses take the first sentence and skip a short heading. Fix-plan uses numbered steps from the answer. The default rollback no longer says to restore the previous snapshot.

### Verification

- `pytest tests/test_verify.py tests/test_synthesis_streaming.py tests/test_mode_nodes.py tests/test_context_graph_store.py tests/test_api_chat.py`
- `npx vitest run src/lib/assistant-answer.test.ts`
- Daily `:3000` / `:8000` still runs the previous release. These fixes are in the checkout until that process is promoted.

### Prevention

- Keep a regression for the truncated delimiter and for a multi-line answer that must survive a refusal-shaped unsupported claim.
- Do not project mode-template steps when the approved resolution lists are present.

### Related Files

- `backend/app/agents/synthesis.py`
- `backend/app/agents/verify.py`
- `backend/app/agents/mode_nodes.py`
- `backend/app/context_graph/projection.py`
- `backend/app/api/chat.py`
- `frontend/src/lib/assistant-answer.ts`
- `frontend/src/hooks/use-chat-stream.ts`

### Date

2026-11-12

## Issue

Cursor MCP could not read or ingest the daily knowledge base

### Symptoms

- `list_projects` from the Cursor Contexto MCP server failed with `password authentication failed for user "contexto"` on `127.0.0.1:5432`.
- `ingest_text` could not run. `CONTEXTO_API_KEY` was unset, and `api_keys` had no rows.

### Root Cause

`.cursor/mcp.json` set only `QDRANT_URL`. The MCP process loaded `backend/.env`, whose `DATABASE_URL` password does not match `~/.contexto/prod/.env`. Ingest also requires a curator or admin API key, and none existed.

### Investigation

- Called the live MCP `list_projects` tool and captured the Postgres authentication error.
- Compared the checkout and daily `DATABASE_URL` values without printing them. Host, port, and user matched. The passwords did not.
- Counted `api_keys` on the daily database. The count was zero.

### Solution

- `backend/scripts/run_contexto_mcp.sh` exports the daily `DATABASE_URL` and `QDRANT_URL`, then starts `python -m app.mcp_server`.
- `CONTEXTO_API_KEYS_FILE` (default `~/.contexto/mcp.keys`, mode `0600`) holds one tenant-scoped curator key per tenant. `backend/scripts/bootstrap_cursor_mcp_keys.py` creates those keys.
- `authorize_mcp` uses the file line for the requested tenant and falls back to `CONTEXTO_API_KEY`.
- `.cursor/mcp.json` calls the launcher and does not store secrets.

### Verification

- `pytest tests/test_mcp_auth.py tests/test_mcp_ingest.py`: 29 passed.
- Against the daily instance: `list_projects` for tenant 1 returned Smoke Project. Ingest into tenant 1 project 11 as `cursor-mcp-probe.md` completed (job 133, 1 chunk). `get_document_content` and `search_knowledge` both returned the probe marker. The chunks and job row were deleted afterward. Ingest authorization succeeded for Harbour Bank projects 16 and 17 with no write. The launcher process stayed up waiting on stdio.

### Prevention

- Do not put `DATABASE_URL`, `QDRANT_URL` passwords, or `ctxo_` keys in `.cursor/mcp.json`.
- After changing the launcher or `~/.contexto/mcp.keys`, reload the MCP server. An already running process keeps the old environment.
- Keep API keys tenant-scoped. Add a line to the key file for a new tenant. Do not let one key authorize a tenant it was not issued for.

### Related Files

- `backend/app/mcp/auth.py`
- `backend/app/mcp/keys.py`
- `backend/scripts/run_contexto_mcp.sh`
- `backend/scripts/bootstrap_cursor_mcp_keys.py`
- `.cursor/mcp.json`
- `docs/AIR_GAPPED_DEPLOYMENT.md`

### Date

2026-11-12

## Issue

Self-registration joined existing tenants by name (EKR-001)

### Symptoms

- `POST /api/auth/register` with the `tenant_name` of an existing tenant returned `200` and a JWT.
- The new user received a `member` role in that tenant without an invitation. Registration worked as self-enrollment into any tenant whose name the caller knew.

### Root Cause

`register` looked up `Tenant.name == payload.tenant_name` and appended the user to the tenant when it existed. Tenant names are guessable, so knowing a name was enough to read that tenant's memory.

### Investigation

- Read `backend/app/api/auth.py` and `membership_role_for_new_tenant` in `backend/app/security/membership.py`.
- The old test `test_register_existing_tenant` asserted `200`, so the behavior was intended at the time and had no negative test.

### Solution

- `register` returns `409` with `{"detail": "Tenant name already exists"}` when the name exists, before creating a user or membership.
- `membership_role_for_new_tenant(is_new_tenant=False)` raises `ValueError`, so no code path can assign self-registered membership in an existing tenant.
- New tenant registration still creates one tenant, one user, and an `admin` membership.

### Verification

- `pytest tests/test_api_auth.py -q`: 14 passed (2026-11-16).
- Tests assert row counts for tenants, users, and memberships stay unchanged on the conflict, duplicate email, and invalid payload paths.

### Prevention

- Joining an existing tenant requires SSO (`OIDC_DEFAULT_TENANT_ID`) or an admin-managed membership. Do not add name-based joining or any other self-enrollment path back.
- E2E and demo scripts fall back to login on `409`. On a database where the tenant exists but the script user does not, that login fails. Create the user through an admin path instead of changing `register`.

### Related Files

- `backend/app/api/auth.py`
- `backend/app/security/membership.py`
- `backend/tests/test_api_auth.py`
- `docs/OIDC_SSO.md`

### Date

2026-11-16

## Issue

Jira and Confluence incremental syncs deleted unchanged evidence (EKR-004)

### Symptoms

- After the first sync, Jira issues and Confluence pages that had not changed disappeared from retrieval.
- A failed project or space lost all of its indexed items, and its later updates were skipped.

### Root Cause

- `JiraSyncer.sync` and `ConfluenceSyncer.sync` queried `updated >= cursor` (JQL) or `lastmodified >= cursor` (CQL), then called `_reconcile_deletes` with no condition. Reconciliation deletes every ledger row not touched in the run. A delta query touches only changed items, so every unchanged item was deleted from Qdrant and the ledger.
- The cursor was shared across projects and saved even when a project failed.

### Investigation

- Read `backend/app/connectors/syncers/base.py`, `delta.py`, `jira.py`, and `confluence.py`. Listed every caller of `_reconcile_deletes`: Jira, Confluence, Azure DevOps (cursor-less runs, errors ignored), and OneNote (all sections, including skipped ones).
- A real-ledger test reproduced the loss: a second Jira run that returned one changed issue deleted the other two (`{'ALPHA/1', 'ALPHA/3'}`).

### Solution

- Added `BaseSyncer._run_scoped_delta_sync` with one cursor per scope stored as `scope_cursors` in `ConnectorInstance.sync_cursor`.
- Reconciliation runs only for a scope fetched without a cursor that finished cleanly, filtered by the literal `source_name` prefix (`startswith(..., autoescape=True)`, so `_` in keys is not a wildcard).
- A complete snapshot runs every `CONNECTOR_FULL_RECONCILE_INTERVAL_HOURS` (default 24, per-instance `full_reconcile_interval_hours`). It also removes scopes dropped from config when no scope failed.
- Empty-text items touch their ledger row. A failed Jira comment fetch fails the project.
- Azure DevOps and OneNote reconcile only the projects or sections they listed.

### Verification

- `pytest tests/test_connector_delta_reconciliation.py tests/test_connector_delta.py -q`: 24 passed. All 19 reconciliation tests failed before the change.
- `pytest -q` (backend): 880 passed, 4 skipped.

### Update 2026-12-19: framework path and Azure DevOps gaps

- Jira and Confluence now run as native framework connectors. Their syncs never delete. Deletes run only in `framework/prune.py`, and the per-instance `full_reconcile_interval_hours` key is not read. `docs/CONNECTOR_EXTENSION.md` Decision 3a describes the current rules.
- EKR-004 validation review found two Azure DevOps data-loss paths in `backend/app/connectors/syncers/azure_devops.py`:
  - One cursor covers all projects, and `sync()` saved it even when a project failed. The framework applies the cursor on `completed_with_errors`, so the failed project's changes in that window were never fetched. Fix: skip `_save_delta_cursor` when `result.errors` is non-empty.
  - `_sync_wikis` skipped a wiki whose page-tree fetch returned non-200, the project still counted as complete, and a cursor-less run then deleted every page of that wiki. Fix: any non-200 other than `404` raises and fails the project. A `404` keeps the project's other work but skips `ado_wiki` reconciliation for it, since the response does not prove the wiki is empty.
  - A cursor-less run reconciled `ado_work_item` and `ado_wiki` for every finished project, even when that source type was disabled in `source_types` and never listed. A validator probe deleted a work item from a wiki-only instance. Fix: reconcile only enabled source types. A wiki entry without an `id` also skips wiki reconciliation for its project.
- Tests: `TestAzureDevOpsPartialFailure` cursor cases, `TestAzureDevOpsSourceTypes` and `TestAzureDevOpsWikiFetchFailure` in `backend/tests/test_connector_delta_reconciliation.py`. Each case failed before its fix.
- Still open: Azure DevOps reconciles only on its first, cursor-less run, so later upstream deletions stay indexed.

### Prevention

- Treat `_reconcile_deletes` as valid only after a complete listing. Pass `source_name_prefix`.
- Existing instances have no `last_full_snapshot_at`, so their first run after deploy is a complete snapshot. Items the bug deleted have no ledger row, so that run re-ingests them.
- A Jira project whose comment endpoint returns a persistent `403` now fails every run and its cursor never advances. Check `completed_with_errors` sync logs for this.

### Related Files

- `backend/app/connectors/delta.py`
- `backend/app/connectors/syncers/base.py`
- `backend/app/connectors/syncers/jira.py`
- `backend/app/connectors/syncers/confluence.py`
- `backend/app/connectors/syncers/azure_devops.py`
- `backend/app/connectors/syncers/onenote.py`
- `backend/tests/test_connector_delta_reconciliation.py`
- `docs/CONNECTOR_EXTENSION.md`

### Date

2026-11-16

## External harnesses received logs and provisional answers

### Symptoms

An MCP client reported invalid JSON at startup and shutdown. The CLI returned draft text when the backend supplied a different final answer.

### Root cause

The MCP process wrote logs to the protocol stream. The CLI and Apex evaluator preferred token events over `done.answer`. The evaluator also counted citation text as answer content.

### Investigation

A separate stdio client discovered six tools but failed on shutdown. A synthetic chat stream reproduced the CLI mismatch. The recorded Apex run credited an unrelated portal fix for a banking question.

### Solution

Route MCP logs to standard error. Require a completed stream for buffered output. Check answer facts independently from citation identity and scope. Reject broken answer envelopes and explicit opening statements of no matching incidents in scoped synthesis without attachments.

### Verification

The stdio client completed discovery, tool dispatch and shutdown. The installed CLI returned the final text and citation from a local test server. See [Apex model checks](../eval/ENTERPRISE_MSP_DEMO.md#run-the-local-model-check) for the separate model quality gate.

### Prevention

Keep process-level tests alongside direct function tests. Do not infer answer quality from protocol success.

### Related files

`backend/app/mcp_server.py`, `cli/src/contexto_cli/main.py`, `backend/scripts/e2e_enterprise_msp.py`, `backend/app/agents/synthesis.py`

### Date

2026-12-14

## Same file path in two repositories overwrote source-code evidence

### Symptoms

Indexing two repositories into one project left only the last repository's chunks for any shared relative path. Source-code citations returned `repo=None`.

### Root cause

Source-code point IDs and stale-revision deletion keyed on `tenant:project:source_type:source_name`, and `source_name` was the relative path. The second repository reused the first repository's point IDs, and its stale-revision delete removed the rest. Synthesis read `metadata.repo`, while ingest writes `repo` at the payload top level.

### Investigation

An in-memory Qdrant run on HEAD `87cae85` ingested `src/retry.py` for `acme/payments` and `globex/payments`. One point remained, from `globex/payments`.

### Solution

EKR-005 adds a `source_key` payload field (`provider|repo|relative_path` for source code, `source_name` otherwise). Point IDs and identity filters use it. Pre-`source_key` points of the same repository are removed on re-ingest, and `backend/scripts/cleanup_legacy_source_code_points.py` removes the rest. Synthesis reads the top-level `repo`. Git-URL ingest records owner-qualified repo names.

### Verification

`backend/tests/test_source_identity.py` (36 tests) runs against stored points in an in-memory Qdrant collection, including cross-tenant, cross-project and cross-provider deletes. A live run on the contexto-dev Qdrant server repeated the scenario in a throwaway collection. 31 of 31 code mutations were caught.

### Prevention

Repository-scoped ingest must pass `repo` and `repo_provider` to `upsert_chunks`. See Decision 7 in `docs/CONNECTOR_EXTENSION.md`.

### Related files

`backend/app/indexing/source_identity.py`, `backend/app/indexing/fingerprint.py`, `backend/app/indexing/versioned_upsert.py`, `backend/app/ingestion/common.py`, `backend/app/ingestion/source_code.py`, `backend/app/api/ingest.py`, `backend/app/agents/synthesis.py`

### Date

2026-12-14

## Issue

Chat sessions could mix tenants and projects after a workspace switch (EKR-006)

### Symptoms

- After switching workspace in the sidebar, the next send failed with `{"detail":"project_id does not belong to tenant_id"}`.
- `POST /api/sessions` stored a session for tenant 4 with a project owned by tenant 1.
- With a session open, `/api/chat` accepted a different `tenant_id` and saved that tenant's citations into the open session. Session approval then copied them into the original tenant's incident memory.

### Root Cause

- `context-selector.tsx` auto-selected `projects[0]` whenever `projectId` was empty. `setTenant` clears the project before the bootstrap provider reloads projects, so the effect picked the previous tenant's first project and never corrected it.
- `chat-interface.tsx` kept `currentSession` across workspace switches.
- `/api/chat` checked access to the session tenant but never compared it with the request tenant. `POST /api/sessions` never checked project ownership.

### Investigation

Browser E2E on the isolated stack (`:3100` / `:8100`). Compared `sessionStorage` (`contexto.projectId=1`) with the rendered project dropdown (Portal, id 5), then queried `chat_sessions` in dev Postgres.

### Solution

- `frontend/src/lib/project-selection.ts` `projectToSelect` filters projects by `tenant_id` and replaces a selection from another tenant.
- `frontend/src/lib/session-scope.ts` `sessionMatchesScope` mirrors the backend rule; `chat-interface.tsx` clears the open session when it no longer matches.
- `/api/chat` returns 422 when a scoped session's tenant differs from the request, or both project IDs are set and differ. `POST /api/sessions` reuses `_validate_project_belongs_to_tenant`.
- Session approval drops persisted citations stamped with another tenant.

### Verification

`backend/tests/test_citation_identity.py::TestScopeModes`, `frontend/src/lib/project-selection.test.ts`, `frontend/src/lib/session-scope.test.ts`. Browser: Harbour Bank to Globex switch kept tenant 4 / project 5 and produced a tenant 4 session with tenant 4 citations only. Live API: mismatched session create and mismatched chat both 422.

### Prevention

Treat the session row as the scope anchor: any write into a session must match its tenant and project. The project bootstrap list can lag a tenant switch, so filter it by `tenant_id` before use.

### Related files

`backend/app/api/chat.py`, `backend/app/api/sessions.py`, `backend/app/api/incident_memory.py`, `frontend/src/components/layout/context-selector.tsx`, `frontend/src/components/chat/chat-interface.tsx`

### Date

2026-12-14

## GitHub per-repo sync tasks skipped every repo after the first; failed syncs advanced cursors

### Symptoms

A GitHub instance with several repos showed one `repo` sync log per run. The other repo tasks logged `sync_skipped_already_running` and never indexed. Separately, a Jira or Confluence sync that failed partway could leave a cursor that skipped items it never indexed on later runs.

### Root cause

`sync_connector_instance` dispatched one Celery task per repo, and each task called `acquire_sync_lock` on the same instance. The first task held the lock, so the rest hit `SyncConflictError` and returned. Cursor writes happened inside the syncer (`save_cursor`, `save_scoped_sync_state`) before the run finished, so the cursor reflected progress the run did not keep.

### Investigation

Read `backend/app/background/tasks/connector_sync.py` and `backend/app/connectors/sync_lock.py` while reviewing Onyx's connector runtime (ADR-0005). The lock is per instance, and the fan-out never passed a `sync_log_id` to the child tasks.

### Solution

CF-1 framework (`backend/app/connectors/framework/`). One attempt per instance runs GitHub repos as checkpoint units (`GitHubSyncer.checkpoint_units()`), so a crash resumes at the failed repo. Cursor writes go through `BaseSyncer._write_cursor_payload`, which the adapter stages on the attempt. `attempts.try_finalize` applies the cursor only when fetching and indexing are complete.

### Verification

`tests/test_connector_framework_legacy.py` covers unit checkpoints and resume, staged cursors applied on success and dropped on index failure, and legacy reconcile through the adapter. `tests/test_native_jira_connector.py` covers per-project cursors, page resume, entity and document failures, and pruning guards. Backend suite 1152 passed, 12 skipped.

### Prevention

Do not fan one instance out into tasks that each take the instance lock. Split work into checkpoint units inside one attempt. Do not write instance cursors from syncer code; stage them.

### Related files

`backend/app/connectors/framework/attempts.py`, `backend/app/connectors/framework/fetch.py`, `backend/app/connectors/framework/legacy.py`, `backend/app/connectors/syncers/base.py`, `backend/app/connectors/syncers/github.py`, `backend/app/background/tasks/connector_sync.py`

### Date

2026-12-15

## Issue

Delegated Microsoft Graph tokens never refreshed

### Symptoms

Teams and OneNote syncs (delegated OAuth) failed with Graph 401 about an hour after the user connected. Reconnecting fixed it for another hour.

### Root cause

`acquire_graph_token` returned the stored `access_token` whenever one existed and only used the refresh token when no access token was stored. The OAuth callback did not store `expires_at`, so nothing knew the token had expired. App (client credentials) clients had a smaller version of the same problem: one `GraphClient` kept one token for the whole sync.

### Investigation

Read `backend/app/connectors/graph/auth.py` and the callback in `backend/app/api/connectors.py` while building the CF-5 credentials provider (`docs/CONNECTOR_FRAMEWORK_SPEC.md`).

### Solution

- The callback stores `expires_at` from `expires_in` (`app/connectors/credentials.py`).
- `GraphTokenProvider` (`app/connectors/graph/session.py`) runs before every Graph request, caches the token, and refreshes 5 minutes before expiry. Delegated refreshes take the lock `graph_token_refresh:{instance_id}`, re-read the stored token inside the lock, and persist the rotated refresh token encrypted. Tokens with no recorded expiry refresh when a refresh token exists.
- `invalid_grant` (400) raises `GraphAuthError`.

### Verification

`backend/tests/test_graph_token_provider.py` (fresh, expired, unknown-age, lock wait, lock holder reuse, timeout, rotation persisted encrypted). Backend suite 1270 passed, 12 skipped. Not run: live Microsoft tenant.

### Impacted files

`backend/app/connectors/graph/auth.py`, `backend/app/connectors/graph/session.py`, `backend/app/connectors/graph/client.py`, `backend/app/connectors/credentials.py`, `backend/app/api/connectors.py`, `backend/app/connectors/syncers/{sharepoint,teams,onenote}.py`

### Date

2026-12-15

## Issue

Verifier crashed when an unsupported claim was an object

### Symptoms

A chat that reached verify could fail the whole answer with `PIPELINE_ERROR` and no tokens. The traceback was `AttributeError: 'dict' object has no attribute 'strip'` inside the verify node.

### Root Cause

`_build_retry_query` and `_strip_unsupported_claims` called `.strip()` on each item from the verifier LLM. That model sometimes returns `{claim, text, statement}` objects instead of strings. A 429 inside synthesis is a different failure: it is not caught there, `error_node` drops the buffered answer, and the route emits `PIPELINE_ERROR`.

### Solution

`_claim_text` in `backend/app/agents/verify.py` turns a string, a dict (`claim` / `text` / `statement`, otherwise JSON), or any other object into text. `_call_verify_llm` coerces unsupported list items the same way.

### Verification

`tests/test_verify.py::test_object_unsupported_claim_is_text`. `pytest tests/test_verify.py`: 10 passed. `ruff check app/agents/verify.py tests/test_verify.py` passed. The live Northline demo failure on 2026-12-15 was OpenAI HTTP 429 `credit_balance_exhausted` during synthesis, not this crash. Use `llama3.2:1b` on the dev stack until that key has credit.

### Related files

`backend/app/agents/verify.py`, `backend/tests/test_verify.py`, `backend/app/agents/synthesis.py`

### Date

2026-12-15

## Issue

Context graph walk crossed the project hub

### Symptoms

Seeding one incident returned other incidents' evidence from the same project. Root-cause titles, action titles, and the verification summary were stored on the resolution and never reached synthesis.

### Root Cause

`traverse_evidence_cypher` walked every allow-listed relationship undirected for up to 3 hops. Every incident has `BELONGS_TO` one `Project` node, so hop 3 is another incident's chunk. `HAS_ROOT_CAUSE`, `HAS_ACTION`, and `VERIFIED_BY` were on that walk and were not returned as text.

### Solution

Retrieval is two directed patterns: `SUPPORTED_BY` from the incident, and `RESOLVED_BY` then `SUPPORTED_BY` for the approved evidence. The second pattern returns the stored titles and verification summary. `BELONGS_TO` is still written. It is not walked. The in-memory store uses the same patterns. Rank fusion kept the vector copy of a chunk and dropped `context_graph`, so the `done` event had a link count and no fact strings. Fusion now copies the fact-bearing graph onto the merged chunk. The chat `done` event and the saved session message carry the strings for the badge. Citations do not.

### Verification

`tests/test_context_graph_recall.py`, `tests/test_context_graph_retrieval.py::TestContextGraphRetrieval::test_overlapping_chunk_keeps_graph_facts`, and `tests/test_neo4j_integration.py::test_neo4j_project_hub_does_not_cross_incidents` against Bolt `:7688`. Daily `RAG_CONTEXT_GRAPH_ENABLED` stays false.

### Prevention

Do not put `BELONGS_TO` back on a variable-length walk. Keep the in-memory store and `traverse_evidence_cypher()` on the same two patterns.

### Related files

`backend/app/context_graph/schema.py`, `backend/app/context_graph/store.py`, `backend/app/context_graph/search.py`, `backend/app/agents/retrieval.py`, `backend/app/agents/synthesis.py`, `backend/app/api/sessions.py`, `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`

### Date

2026-12-15
