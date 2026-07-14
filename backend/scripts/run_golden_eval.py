#!/usr/bin/env python3
"""Run golden-set retrieval evaluation (R4).

Usage:
    cd backend
    python scripts/run_golden_eval.py --tenant-id 1 --project-id 1

Requires ingested ShopMax/ecommerce KB content in Qdrant for meaningful scores.
"""

from __future__ import annotations

import argparse
import json
import sys

from app.eval.golden import load_golden_cases, run_retrieval_eval


def main() -> int:
    parser = argparse.ArgumentParser(description="Golden-set retrieval eval")
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--project-id", type=int, default=None)
    parser.add_argument("--k", type=int, default=None)
    parser.add_argument("--cases", type=str, default=None, help="Path to cases JSON")
    args = parser.parse_args()

    cases = load_golden_cases() if not args.cases else None
    if args.cases:
        from pathlib import Path
        from app.eval.golden import load_golden_cases as load

        cases = load(Path(args.cases))

    report = run_retrieval_eval(
        tenant_id=args.tenant_id,
        project_id=args.project_id,
        cases=cases,
        k=args.k,
    )

    print(json.dumps(report, indent=2))
    print(f"\nMean recall@{report['k']}: {report['mean_recall_at_k']:.2%} ({report['case_count']} cases)")

    return 0 if report["mean_recall_at_k"] >= 0.5 else 1


if __name__ == "__main__":
    sys.exit(main())
