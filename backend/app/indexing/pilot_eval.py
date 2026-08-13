"""CocoIndex pilot go/no-go evaluation helpers (ADR-0003 gates)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from qdrant_client.http import models as qm

from app.config import get_settings
from app.vectordb.client import get_qdrant_client


@dataclass
class GateResult:
    gate: str
    passed: bool
    detail: str
    metrics: dict[str, Any] = field(default_factory=dict)


@dataclass
class PilotEvalReport:
    results: list[GateResult]
    go: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "go": self.go,
            "results": [asdict(r) for r in self.results],
        }


def overlap_at_k(main_ids: list[str], pilot_ids: list[str], *, k: int = 10) -> float:
    """Jaccard-style overlap of top-k source_name sets (order-insensitive)."""
    a = set(main_ids[:k])
    b = set(pilot_ids[:k])
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def check_failure_recovery_contract(
    *,
    non_strict_continues: bool,
    strict_raises: bool,
) -> GateResult:
    """Unit-checkable failure-recovery gate from dual-write contract tests."""
    passed = non_strict_continues and strict_raises
    return GateResult(
        gate="failure_recovery",
        passed=passed,
        detail=(
            "non-strict continues on shadow failure; strict raises"
            if passed
            else "failure-recovery contract mismatch"
        ),
        metrics={
            "non_strict_continues": non_strict_continues,
            "strict_raises": strict_raises,
        },
    )


def check_tenant_isolation(
    *,
    tenant_a: int,
    tenant_b: int,
    project_id: int,
    collection_name: str | None = None,
    limit: int = 100,
) -> GateResult:
    """Fail if tenant B filter returns any tenant A points (or vice versa)."""
    settings = get_settings()
    collection = collection_name or settings.cocoindex_pilot_collection
    client = get_qdrant_client()

    def _scroll_tenant(tenant_id: int) -> list[dict[str, Any]]:
        points, _ = client.scroll(
            collection_name=collection,
            scroll_filter=qm.Filter(
                must=[
                    qm.FieldCondition(
                        key="tenant_id",
                        match=qm.MatchValue(value=str(tenant_id)),
                    ),
                    qm.FieldCondition(
                        key="project_id",
                        match=qm.MatchValue(value=str(project_id)),
                    ),
                ]
            ),
            limit=limit,
            with_payload=True,
        )
        return [p.payload or {} for p in points]

    a_points = _scroll_tenant(tenant_a)
    b_points = _scroll_tenant(tenant_b)
    cross_a = [p for p in a_points if str(p.get("tenant_id")) != str(tenant_a)]
    cross_b = [p for p in b_points if str(p.get("tenant_id")) != str(tenant_b)]
    leaked = len(cross_a) + len(cross_b)
    passed = leaked == 0
    return GateResult(
        gate="isolation",
        passed=passed,
        detail="0 cross-tenant payload leaks" if passed else f"{leaked} cross-tenant leaks",
        metrics={
            "tenant_a_points": len(a_points),
            "tenant_b_points": len(b_points),
            "leaks": leaked,
            "collection": collection,
        },
    )


def check_hybrid_overlap(
    *,
    main_source_names: list[str],
    pilot_source_names: list[str],
    k: int = 10,
    threshold: float = 0.7,
) -> GateResult:
    score = overlap_at_k(main_source_names, pilot_source_names, k=k)
    passed = score >= threshold
    return GateResult(
        gate="hybrid_retrieval",
        passed=passed,
        detail=f"overlap@{k}={score:.3f} (threshold {threshold})",
        metrics={"overlap_at_k": score, "k": k, "threshold": threshold},
    )


def check_freshness(
    *,
    expected_source_name: str,
    main_revision: str | None,
    pilot_revision: str | None,
    lag_sync_intervals: float,
    max_lag_intervals: float = 2.0,
) -> GateResult:
    revisions_match = (
        main_revision is not None
        and pilot_revision is not None
        and main_revision == pilot_revision
    )
    lag_ok = lag_sync_intervals <= max_lag_intervals
    passed = revisions_match and lag_ok
    return GateResult(
        gate="freshness",
        passed=passed,
        detail=(
            f"source={expected_source_name} revisions_match={revisions_match} "
            f"lag_intervals={lag_sync_intervals}"
        ),
        metrics={
            "main_revision": main_revision,
            "pilot_revision": pilot_revision,
            "lag_sync_intervals": lag_sync_intervals,
            "max_lag_intervals": max_lag_intervals,
        },
    )


def build_report(results: list[GateResult]) -> PilotEvalReport:
    return PilotEvalReport(results=results, go=all(r.passed for r in results))
