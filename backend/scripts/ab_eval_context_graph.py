#!/usr/bin/env python3
"""ShopMax vector-only vs vector+graph A/B for the incident context graph.

Default uses the in-memory store so CI/offline runs are not blocked.
Pass --live-neo4j to project onto the configured Bolt store.
"""

from __future__ import annotations

import argparse
import json

from app.context_graph.ab_eval import DEFAULT_OUT, run_ab_eval


def main() -> int:
    parser = argparse.ArgumentParser(description="Incident context-graph A/B eval")
    parser.add_argument(
        "--live-neo4j",
        action="store_true",
        help="Project ShopMax fixtures onto live Neo4j and record neo4j_live=true",
    )
    args = parser.parse_args()
    payload = run_ab_eval(live_neo4j=args.live_neo4j)
    print(json.dumps({"out": str(DEFAULT_OUT), "recall_gain": payload["delta"]["recall_gain"], "neo4j_live": payload["neo4j_live"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
