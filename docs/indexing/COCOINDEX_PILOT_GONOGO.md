# CocoIndex Pilot Go / No-Go

Date opened: 2026-08-13  
Status: **pending staging sign-off** (contract gates green in CI)

## Decision rule

Production must keep **versioned upsert** as the default writer (`COCOINDEX_PILOT_ENABLED=false`) until this document records a signed **GO** with all four ADR-0003 gates passing in staging.

Pilot behavior (CI-IDX-2): dual-write shadow into `COCOINDEX_PILOT_COLLECTION`. Query routing still uses the main collection.

## Gates

| Gate | Criteria | How to measure | Result | Notes |
|------|----------|----------------|--------|-------|
| Freshness | p95 lag ≤ 2 sync intervals; main + pilot share active `source_revision` after update | Update one SharePoint page/doc; re-sync; compare revisions | _pending_ | |
| Isolation | 0 cross-tenant hits | `check_tenant_isolation` scroll on pilot collection | _pending_ | |
| Hybrid retrieval | overlap@10 ≥ 0.7 vs main on golden SharePoint queries | Capture top-10 `source_name` lists; `check_hybrid_overlap` | _pending_ | Tune threshold after first run |
| Failure-recovery | non-strict continues; strict fails scope | Unit tests + inject shadow failure | **pass (CI)** | `tests/test_cocoindex_pilot.py` |

### No-go triggers

- Any isolation miss
- Cursor advances after failed **production** write
- Pilot reports success without points in `COCOINDEX_PILOT_COLLECTION`
- Silent stub behavior (import-only, no shadow write)

## Commands

```bash
cd backend
source .venv/bin/activate

# CI-safe contract mode (never grants production GO)
python scripts/run_cocoindex_pilot_eval.py --mode contract

# Staging (requires pilot sync into Qdrant + measured overlap/freshness inputs)
python scripts/run_cocoindex_pilot_eval.py --mode staging \
  --tenant-a 1 --tenant-b 2 --project-id 1 \
  --main-sources src1,src2,src3 \
  --pilot-sources src1,src2,src3 \
  --source-name '{site_id}/pages/{page_id}' \
  --main-revision '<rev>' --pilot-revision '<rev>' \
  --lag-intervals 1.0
```

Focused regression suite:

```bash
pytest tests/test_indexing_versioned.py tests/test_cocoindex_pilot.py \
  tests/test_cocoindex_pilot_eval.py tests/test_sharepoint_syncer.py -v
```

## Staging run log

| Date | Operator | Mode | GO? | Artifact |
|------|----------|------|-----|----------|
| 2026-08-13 | CI / local | contract | no (by design) | failure-recovery + helper unit tests green |

## Sign-off

- Reviewer: _pending_
- Date: _pending_
- Decision: _pending_ (GO / NO-GO)
- Follow-ups: _pending_

## Related

- ADR-0003 — optional pilot; versioned upsert default
- `backend/app/indexing/cocoindex_pilot.py` — dual-write shadow
- `backend/app/indexing/pilot_eval.py` — gate helpers
- `backend/scripts/run_cocoindex_pilot_eval.py` — harness
