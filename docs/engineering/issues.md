# Engineering issues knowledge base

Use this file to capture difficult bugs and platform constraints that should not be rediscovered in future sessions.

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
