#!/usr/bin/env python3
"""Delete source-code points indexed before `source_key` (EKR-005), then resync repos."""

from __future__ import annotations

import argparse
import json
import sys

from app.indexing.source_identity import delete_legacy_source_code_points


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Remove legacy source-code points that lack source_key")
    parser.add_argument("--tenant-id", type=int, default=None)
    parser.add_argument("--project-id", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true", help="count matching points without deleting")
    parser.add_argument("--all-tenants", action="store_true", help="allow a delete with no --tenant-id")
    args = parser.parse_args(argv)
    if args.tenant_id is None and not args.dry_run and not args.all_tenants:
        print("refusing to delete across every tenant: pass --tenant-id, --dry-run or --all-tenants", file=sys.stderr)
        return 2
    matched = delete_legacy_source_code_points(
        tenant_id=args.tenant_id,
        project_id=args.project_id,
        dry_run=args.dry_run,
    )
    print(
        json.dumps(
            {
                "tenant_id": args.tenant_id,
                "project_id": args.project_id,
                "dry_run": args.dry_run,
                "matched": matched,
                "deleted": 0 if args.dry_run else matched,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
