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
