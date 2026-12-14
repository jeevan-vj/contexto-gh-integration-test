# Embedding Operations Runbook (E1)

## Rule

**The same embedding provider and model must be used for ingest and query.**

Configured via:

- `EMBEDDING_PROVIDER` — `openai`, `ollama`, `azure_openai`, `bedrock`, `gemini`, `generic_openai`
- Provider-specific model env vars (e.g. `OPENAI_EMBEDDING_MODEL`, `OLLAMA_EMBEDDING_MODEL`)

Chat LLM (`LLM_PROVIDER`) is independent. Jan at `http://127.0.0.1:1337/v1` is for **chat only** unless you also expose a compatible embeddings API.

## Changing the embedding model

1. **Stop** ingestion jobs and chat traffic (or accept mixed-index risk).
2. Note current index metadata: `GET /api/llm/index-metadata/{tenant_id}`.
3. If `mismatch: true`, run **re-index** (step 8) or re-ingest manually.
4. Update `.env` embedding settings.
5. **Delete or migrate** the Qdrant collection if vector dimension changes — see `python scripts/migrate_hybrid.py` for hybrid migrations.
6. Re-ingest documents/connectors for each tenant/project.
7. Verify: `GET /api/llm/status` → `embedding.ok: true`.
8. Re-index documents (E3): `POST /api/ingest/reindex?tenant_id=X&project_id=Y`, poll `GET /api/ingest/reindex/{job_id}`.

## Dimension mismatch

On startup, `ensure_collection()` raises `EmbeddingDimensionMismatchError` if the collection vector size does not match the active model. Fix by deleting the collection or switching back to the original model.

## Tenant index metadata (E2 / J3)

After each successful `upsert_chunks`, the tenant row stores:

- `index_embedding_provider`
- `index_embedding_model`
- `index_updated_at`

Use the API or UI banner when `mismatch` is true between index metadata and current env.

## Source-code identity reindex (EKR-005, 2026-12-14)

Source-code points now carry `source_key = provider|repo|relative_path`, and their point IDs derive from it. Points indexed before this change have no `source_key`. Non-code sources keep their IDs and need no action.

A re-ingest or connector resync of a repository removes that repository's legacy points. For repositories you will not resync, or to clear points from removed repositories:

1. Count legacy points without deleting:
   `cd backend && python scripts/cleanup_legacy_source_code_points.py --dry-run [--tenant-id X] [--project-id Y]`
2. Delete them with the same command without `--dry-run`. A delete without `--tenant-id` exits 2 unless you add `--all-tenants`. A second run reports `matched: 0`.
3. Resync each repository (connector sync, `POST /api/ingest/source-code-git`, or zip upload) so its code is indexed with `source_key`.

Run step 1 against the target instance's `QDRANT_URL` and `QDRANT_COLLECTION`. Git-URL ingests now record owner-qualified repo names (`acme/api` instead of `api`), so points ingested earlier under the short name only leave through this cleanup.

## Health checks

- `GET /api/llm/status` — chat + embedding probe (E6)
- `GET /api/llm/index-metadata/{tenant_id}` — index vs current config (J3)
