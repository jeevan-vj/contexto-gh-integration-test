"""Unit tests for CocoIndex pilot go/no-go helpers."""

from app.indexing.pilot_eval import (
    build_report,
    check_failure_recovery_contract,
    check_freshness,
    check_hybrid_overlap,
    overlap_at_k,
)


def test_overlap_at_k_identical():
    assert overlap_at_k(["a", "b", "c"], ["c", "b", "a"], k=3) == 1.0


def test_overlap_at_k_partial():
    score = overlap_at_k(["a", "b", "c", "d"], ["a", "x", "y", "z"], k=3)
    assert 0.0 < score < 1.0


def test_hybrid_overlap_gate_threshold():
    # 9/10 shared → Jaccard 9/11 ≈ 0.818 >= 0.7
    ok = check_hybrid_overlap(
        main_source_names=["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"],
        pilot_source_names=["a", "b", "c", "d", "e", "f", "g", "h", "i", "z"],
        k=10,
        threshold=0.7,
    )
    assert ok.passed is True
    fail = check_hybrid_overlap(
        main_source_names=["a", "b", "c"],
        pilot_source_names=["x", "y", "z"],
        k=10,
        threshold=0.7,
    )
    assert fail.passed is False


def test_failure_recovery_contract_gate():
    assert check_failure_recovery_contract(
        non_strict_continues=True,
        strict_raises=True,
    ).passed
    assert not check_failure_recovery_contract(
        non_strict_continues=True,
        strict_raises=False,
    ).passed


def test_freshness_gate():
    ok = check_freshness(
        expected_source_name="site/pages/1",
        main_revision="rev-1",
        pilot_revision="rev-1",
        lag_sync_intervals=1.0,
    )
    assert ok.passed
    bad = check_freshness(
        expected_source_name="site/pages/1",
        main_revision="rev-1",
        pilot_revision="rev-2",
        lag_sync_intervals=0.5,
    )
    assert not bad.passed


def test_build_report_go_requires_all_gates():
    results = [
        check_failure_recovery_contract(non_strict_continues=True, strict_raises=True),
        check_freshness(
            expected_source_name="x",
            main_revision="r",
            pilot_revision="r",
            lag_sync_intervals=0.0,
        ),
    ]
    report = build_report(results)
    assert report.go is True
    results.append(
        check_hybrid_overlap(
            main_source_names=["a"],
            pilot_source_names=["b"],
            threshold=0.7,
        )
    )
    assert build_report(results).go is False
