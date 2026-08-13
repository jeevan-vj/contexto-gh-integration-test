#!/usr/bin/env python3
"""Run CocoIndex pilot go/no-go gates (ADR-0003).

Modes:
  contract  — offline contract checks (CI-safe; no live Graph/Qdrant required)
  staging   — isolation scroll against Qdrant pilot collection + optional overlap inputs

Usage:
  cd backend
  python scripts/run_cocoindex_pilot_eval.py --mode contract
  python scripts/run_cocoindex_pilot_eval.py --mode staging \\
      --tenant-a 1 --tenant-b 2 --project-id 1 \\
      --main-sources a,b,c --pilot-sources a,b,x \\
      --source-name site/pages/1 --main-revision rev1 --pilot-revision rev1 \\
      --lag-intervals 1.0

Record results in docs/indexing/COCOINDEX_PILOT_GONOGO.md before production enablement.
"""

from __future__ import annotations

import argparse
import json
import sys

from app.indexing.pilot_eval import (
    build_report,
    check_failure_recovery_contract,
    check_freshness,
    check_hybrid_overlap,
    check_tenant_isolation,
)


def _split_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


def run_contract() -> dict:
    # Mirrors backend/tests/test_cocoindex_pilot.py dual-write contract.
    results = [
        check_failure_recovery_contract(non_strict_continues=True, strict_raises=True),
        check_freshness(
            expected_source_name="contract://sharepoint_page",
            main_revision="rev-contract",
            pilot_revision="rev-contract",
            lag_sync_intervals=0.0,
        ),
        check_hybrid_overlap(
            main_source_names=[f"s{i}" for i in range(10)],
            pilot_source_names=[f"s{i}" for i in range(9)] + ["x"],
            k=10,
            threshold=0.7,
        ),
    ]
    report = build_report(results)
    # Isolation requires live Qdrant; mark deferred in contract mode.
    payload = report.to_dict()
    payload["mode"] = "contract"
    payload["note"] = "isolation gate requires --mode staging against Qdrant"
    payload["go"] = False  # contract mode never grants production go
    return payload


def run_staging(args: argparse.Namespace) -> dict:
    results = [
        check_failure_recovery_contract(non_strict_continues=True, strict_raises=True),
        check_tenant_isolation(
            tenant_a=args.tenant_a,
            tenant_b=args.tenant_b,
            project_id=args.project_id,
            collection_name=args.collection,
        ),
        check_hybrid_overlap(
            main_source_names=_split_csv(args.main_sources),
            pilot_source_names=_split_csv(args.pilot_sources),
            k=args.k,
            threshold=args.overlap_threshold,
        ),
        check_freshness(
            expected_source_name=args.source_name,
            main_revision=args.main_revision,
            pilot_revision=args.pilot_revision,
            lag_sync_intervals=args.lag_intervals,
            max_lag_intervals=args.max_lag_intervals,
        ),
    ]
    report = build_report(results)
    payload = report.to_dict()
    payload["mode"] = "staging"
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="CocoIndex pilot go/no-go eval")
    parser.add_argument("--mode", choices=("contract", "staging"), default="contract")
    parser.add_argument("--tenant-a", type=int, default=1)
    parser.add_argument("--tenant-b", type=int, default=2)
    parser.add_argument("--project-id", type=int, default=1)
    parser.add_argument("--collection", type=str, default=None)
    parser.add_argument("--main-sources", type=str, default="")
    parser.add_argument("--pilot-sources", type=str, default="")
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--overlap-threshold", type=float, default=0.7)
    parser.add_argument("--source-name", type=str, default="site/pages/1")
    parser.add_argument("--main-revision", type=str, default=None)
    parser.add_argument("--pilot-revision", type=str, default=None)
    parser.add_argument("--lag-intervals", type=float, default=0.0)
    parser.add_argument("--max-lag-intervals", type=float, default=2.0)
    args = parser.parse_args()

    if args.mode == "contract":
        payload = run_contract()
    else:
        payload = run_staging(args)

    print(json.dumps(payload, indent=2))
    if args.mode == "staging":
        return 0 if payload["go"] else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
