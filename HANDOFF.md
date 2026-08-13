# Project Status

Current branch: `main`

Current milestone: Value-prop demo tenant seeded + proven (ShopMax Org Scenario)

Completion percentage: Demo ready locally; CocoIndex staging GO still open

---

## Completed (this slice)

- **Value-prop proof (2026-08-13):** Re-seeded tenant **ShopMax Org Scenario** (`tenant_id=12`) / project **Checkout Platform** (`project_id=15`) with docs, KT, tickets, GitHub, chat, pipeline, email, source code. E2E: ingest **20/20**, queries **6/6**. Live ask recalled **PG-001** for Flash Friday timeouts with citations. Demo: [`docs/eval/VALUE_PROP_DEMO.md`](docs/eval/VALUE_PROP_DEMO.md). Login: `org-scenario@shopmax.com` / `org-scenario-pass-2026`.
- **CI-IDX-1..3** (prior): CocoIndex harden — code complete; staging GO pending (see below).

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

1. **Demo now:** login per [`docs/eval/VALUE_PROP_DEMO.md`](docs/eval/VALUE_PROP_DEMO.md); ask Flash Friday timeout question; show PG-001 citations.
2. Operator Entra/sandbox setup per [`docs/M365_INCREMENTAL_SYNC_SPEC.md`](docs/M365_INCREMENTAL_SYNC_SPEC.md).
3. Enable CocoIndex pilot in staging only; run `--mode staging` eval; fill [`docs/indexing/COCOINDEX_PILOT_GONOGO.md`](docs/indexing/COCOINDEX_PILOT_GONOGO.md).
4. Do not flip production pilot/query routing without signed GO.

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
