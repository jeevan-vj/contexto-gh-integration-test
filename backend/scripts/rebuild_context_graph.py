#!/usr/bin/env python3
"""Clear Contexto-managed Neo4j labels and reproject from Postgres + Qdrant."""

from __future__ import annotations

import argparse
import json
import sys

from app.context_graph.rebuild import rebuild_context_graph


def main() -> int:
    parser = argparse.ArgumentParser(description="Rebuild the incident context graph projection")
    parser.add_argument("--tenant-id", type=int, default=None)
    args = parser.parse_args()
    result = rebuild_context_graph(tenant_id=args.tenant_id)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
