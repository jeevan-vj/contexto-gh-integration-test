# Project Status

Current branch: `main`

Current milestone: CocoIndex harden (CI-IDX-1..3) — code complete; staging GO pending

Completion percentage: 100% (implementation) / staging sign-off open

---

## Completed (this slice)

- **CI-IDX-1**: SharePoint documents → `extract_document_text` + `index_canonical_record` with `source_updated_at`; stale-revision delete failures log `stale_revision_delete_failed` and re-raise; `INDEXING_USE_LEGACY_DELETE_BEFORE` wired in `upsert_chunks`; `.env.example` documents indexing/pilot flags.
- **CI-IDX-2**: `upsert_chunks_versioned(..., collection_name=)`; dual-write shadow pilot to `COCOINDEX_PILOT_COLLECTION`; `COCOINDEX_PILOT_STRICT`; structured `cocoindex_pilot_write_ok|fail` logs; `ensure_collection(collection_name=)`.
- **CI-IDX-3**: [`docs/indexing/COCOINDEX_PILOT_GONOGO.md`](docs/indexing/COCOINDEX_PILOT_GONOGO.md), [`backend/app/indexing/pilot_eval.py`](backend/app/indexing/pilot_eval.py), [`backend/scripts/run_cocoindex_pilot_eval.py`](backend/scripts/run_cocoindex_pilot_eval.py).

---

## Verification (2026-08-13)

**Passed**

- `pytest tests/test_indexing_versioned.py tests/test_cocoindex_pilot.py tests/test_cocoindex_pilot_eval.py tests/test_sharepoint_syncer.py -v` (21 tests)
- `python scripts/run_cocoindex_pilot_eval.py --mode contract` (contract helpers; does not grant production GO)

**Not run**

- Full backend suite
- Live Microsoft sandbox sync
- Staging `--mode staging` Qdrant isolation / overlap / freshness measurement
- CocoIndex production enablement (intentionally off)

---

## Important decisions

- ADR-0003 amended: pilot = dual-write shadow, not import stub; query path stays on main collection until signed GO.
- Full CocoIndex ETL + Postgres metadata store deferred (needs superseding ADR).
- Production default remains versioned upsert (`COCOINDEX_PILOT_ENABLED=false`).

---

## Next steps

1. Operator Entra/sandbox setup per [`docs/M365_INCREMENTAL_SYNC_SPEC.md`](docs/M365_INCREMENTAL_SYNC_SPEC.md).
2. Enable pilot in staging only; sync SharePoint/Teams/OneNote; run `--mode staging` eval; fill results in [`docs/indexing/COCOINDEX_PILOT_GONOGO.md`](docs/indexing/COCOINDEX_PILOT_GONOGO.md).
3. Do not flip production pilot/query routing without signed GO.
4. Optional: SharePoint discovery pickers UI; remaining STAB-004/006/007 items.

---

## Key files

- `backend/app/indexing/cocoindex_pilot.py`
- `backend/app/indexing/versioned_upsert.py`
- `backend/app/indexing/pilot_eval.py`
- `backend/app/connectors/syncers/sharepoint.py`
- `backend/app/ingestion/documents.py`
- `backend/app/vectordb/collections.py`
- `docs/indexing/COCOINDEX_PILOT_GONOGO.md`
- `docs/architecture/ADR-0003-microsoft-graph-connectors.md`

---

## Next recommended prompt

```
Run staging CocoIndex go/no-go: enable COCOINDEX_PILOT_ENABLED on a sandbox tenant, sync SharePoint/Teams/OneNote, measure freshness/isolation/hybrid overlap with scripts/run_cocoindex_pilot_eval.py --mode staging, and record pass/fail in docs/indexing/COCOINDEX_PILOT_GONOGO.md. Keep production pilot off.
```
