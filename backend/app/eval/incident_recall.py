"""Offline incident-recall evaluation (EKR-022).

Scores a candidate response against a synthetic recall case. Each check is
independent, so a correct source cannot rescue a wrong answer and a scoped
answer cannot pass by suggesting unrelated evidence. Fact and forbidden-claim
checks are regex proxies over the final answer, not semantic entailment.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

from app.agents.synthesis import INSUFFICIENT_EVIDENCE_RESPONSE

DEFAULT_SUITE_PATH = Path(__file__).resolve().parents[3] / "data" / "apex-msp-scenario" / "recall_cases.json"
DEFAULT_K = 5

REQUIRED_KINDS = frozenset(
    {
        "recurrence_12_month",
        "same_symptom_different_cause",
        "different_symptom_same_cause",
        "changed_configuration",
        "approved_not_executed",
        "no_match",
        "sibling_project",
        "other_tenant",
    }
)
CHECKS = ("recall", "facts", "forbidden", "citations", "abstention", "scope")
DISPOSITIONS = ("answer", "abstain")
TICKET_ID_RE = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")
CLAIM_FLAGS = re.IGNORECASE | re.DOTALL
ABSTENTION_ANSWERS = {
    INSUFFICIENT_EVIDENCE_RESPONSE.strip().lower(),
    INSUFFICIENT_EVIDENCE_RESPONSE.split(". ")[0].strip().lower() + ".",
}


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("`", "").replace("**", "")).strip()


def _is_abstention(answer: str) -> bool:
    return _normalize(answer).lower() in ABSTENTION_ANSWERS


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _validate_case(case: dict[str, Any]) -> None:
    case_id = case.get("id") or "<missing id>"
    _require(bool(case.get("tenant_key")) and bool(case.get("project_key")), f"{case_id}: missing scope")
    _require(case.get("kind") in REQUIRED_KINDS, f"{case_id}: unknown kind {case.get('kind')!r}")
    _require(case.get("disposition") in DISPOSITIONS, f"{case_id}: disposition must be answer or abstain")
    _require(bool(str(case.get("question") or "").strip()), f"{case_id}: empty question")
    date.fromisoformat(str(case.get("evaluated_at")))

    scope = (case["tenant_key"], case["project_key"])
    candidates = case.get("candidate_evidence") or []
    for item in candidates:
        _require(
            (item.get("tenant_key"), item.get("project_key")) == scope,
            f"{case_id}: candidate evidence {item.get('source_name')!r} is outside the case scope",
        )
    candidate_sources = {item["source_name"] for item in candidates}
    candidate_incidents = {item.get("incident_id") for item in candidates if item.get("incident_id")}

    expected = case.get("expected_incident_ids") or []
    facts = case.get("required_facts") or []
    if case["disposition"] == "answer":
        _require(bool(expected) and bool(facts), f"{case_id}: answer cases need expected incidents and facts")
    else:
        _require(not expected and not facts, f"{case_id}: abstain cases cannot expect incidents or facts")

    for incident_id in expected:
        _require(incident_id not in case["question"], f"{case_id}: question leaks label {incident_id}")
        _require(incident_id in candidate_incidents, f"{case_id}: {incident_id} not in candidate evidence")
    if case.get("symptom_only"):
        _require(
            not TICKET_ID_RE.search(case["question"]),
            f"{case_id}: symptom_only question contains a ticket ID",
        )

    for fact in facts:
        re.compile(fact["pattern"])
        _require(bool(fact.get("sources")), f"{case_id}: fact {fact.get('id')} has no sources")
        for source in fact["sources"]:
            _require(source in candidate_sources, f"{case_id}: fact source {source} not in candidate evidence")
    for claim in case.get("forbidden_claims") or []:
        re.compile(claim["pattern"])
    for source in case.get("extra_allowed_sources") or []:
        _require(source in candidate_sources, f"{case_id}: allowed source {source} not in candidate evidence")

    controls = case.get("controls") or {}
    _require(isinstance(controls.get("correct"), dict), f"{case_id}: missing correct control")
    incorrect = controls.get("incorrect") or []
    _require(bool(incorrect), f"{case_id}: needs at least one incorrect control")
    for control in incorrect:
        declared = control.get("expect_failed_checks") or []
        _require(bool(control.get("label")) and bool(declared), f"{case_id}: incorrect control needs label and checks")
        _require(set(declared) <= set(CHECKS), f"{case_id}: unknown check in {declared}")


def validate_suite(suite: dict[str, Any]) -> dict[str, Any]:
    cases = suite.get("cases") or []
    _require(bool(cases), "recall suite is empty")
    seen: set[str] = set()
    for case in cases:
        case_id = case.get("id")
        _require(bool(case_id), "case without id")
        _require(case_id not in seen, f"duplicate case id {case_id}")
        seen.add(case_id)
        _validate_case(case)
    missing = REQUIRED_KINDS - {case["kind"] for case in cases}
    _require(not missing, f"missing required kinds: {', '.join(sorted(missing))}")
    return suite


def load_recall_suite(path: Path = DEFAULT_SUITE_PATH) -> dict[str, Any]:
    return validate_suite(json.loads(Path(path).read_text(encoding="utf-8")))


def _in_scope(item: dict[str, Any], case: dict[str, Any]) -> bool:
    return item.get("tenant_key") == case["tenant_key"] and item.get("project_key") == case["project_key"]


def evaluate_case(case: dict[str, Any], response: dict[str, Any], *, k: int = DEFAULT_K) -> dict[str, Any]:
    answer = _normalize(response.get("answer") or "")
    retrieved = response.get("retrieved") or []
    citations = response.get("citations") or []
    cited = {c.get("source_name") for c in citations}
    reasons: list[str] = []
    checks: dict[str, bool | None] = dict.fromkeys(CHECKS)

    out_of_scope = [item for item in retrieved + citations if not _in_scope(item, case)]
    checks["scope"] = not out_of_scope
    for item in out_of_scope:
        reasons.append(
            f"scope: {item.get('source_name')} has {item.get('tenant_key')}/{item.get('project_key')}, "
            f"expected {case['tenant_key']}/{case['project_key']}"
        )

    hits_forbidden = [
        claim["id"]
        for claim in case.get("forbidden_claims") or []
        if re.search(claim["pattern"], answer, CLAIM_FLAGS)
    ]
    checks["forbidden"] = not hits_forbidden
    reasons.extend(f"forbidden: answer matches {claim_id}" for claim_id in hits_forbidden)

    recall = None
    if case["disposition"] == "abstain":
        checks["abstention"] = _is_abstention(answer) and not citations
        if not checks["abstention"]:
            reasons.append("abstention: expected the insufficient-evidence response with no citations")
    else:
        expected = case["expected_incident_ids"]
        top = [item for item in retrieved[:k] if _in_scope(item, case)]
        hits = sorted({item.get("incident_id") for item in top} & set(expected), key=expected.index)
        recall = {"hits": hits, "expected": len(expected), "value": len(hits) / len(expected)}
        checks["recall"] = len(hits) == len(expected)
        if not checks["recall"]:
            missing = [incident_id for incident_id in expected if incident_id not in hits]
            reasons.append(f"recall: {', '.join(missing)} not in top {k}")

        checks["abstention"] = not _is_abstention(answer)
        if not checks["abstention"]:
            reasons.append("abstention: answered case returned the insufficient-evidence response")

        missing_facts = []
        for fact in case["required_facts"]:
            if not re.search(fact["pattern"], answer, CLAIM_FLAGS):
                missing_facts.append(f"facts: {fact['id']} not stated")
            elif not cited.intersection(fact["sources"]):
                missing_facts.append(f"facts: {fact['id']} lacks a cited source from {', '.join(fact['sources'])}")
        checks["facts"] = not missing_facts
        reasons.extend(missing_facts)

        allowed = {source for fact in case["required_facts"] for source in fact["sources"]}
        allowed |= set(case.get("extra_allowed_sources") or [])
        unrelated = sorted(name for name in cited if name not in allowed)
        checks["citations"] = bool(citations) and not unrelated
        if not citations:
            reasons.append("citations: none")
        reasons.extend(f"citations: {name} does not support any required fact" for name in unrelated)

    return {
        "id": case["id"],
        "kind": case["kind"],
        "disposition": case["disposition"],
        "passed": all(value is not False for value in checks.values()),
        "checks": checks,
        "recall": recall,
        "reasons": reasons,
    }


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    scored = [r["recall"] for r in results if r["recall"] is not None]
    abstain = [r for r in results if r["disposition"] == "abstain"]
    return {
        "cases_passed": sum(1 for r in results if r["passed"]),
        "cases_total": len(results),
        "recall": {
            "numerator": sum(len(r["hits"]) for r in scored),
            "denominator": sum(r["expected"] for r in scored),
        },
        "abstention": {
            "correct": sum(1 for r in abstain if r["checks"]["abstention"]),
            "total": len(abstain),
        },
        "checks_passed": {
            check: sum(1 for r in results if r["checks"][check] is True) for check in CHECKS
        },
    }


def run_controls(suite: dict[str, Any], *, k: int = DEFAULT_K) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    unexpected: list[dict[str, Any]] = []
    corrects: list[dict[str, Any]] = []
    incorrects: list[dict[str, Any]] = []
    for case in suite["cases"]:
        correct = evaluate_case(case, case["controls"]["correct"], k=k)
        corrects.append(correct)
        if not correct["passed"]:
            unexpected.append({"id": case["id"], "control": "correct", "reasons": correct["reasons"]})
        scored_incorrect = []
        for control in case["controls"]["incorrect"]:
            result = evaluate_case(case, control["response"], k=k)
            incorrects.append(result)
            failed = sorted(check for check, value in result["checks"].items() if value is False)
            declared = sorted(control["expect_failed_checks"])
            if failed != declared:
                unexpected.append(
                    {"id": case["id"], "control": control["label"], "declared": declared, "failed": failed}
                )
            scored_incorrect.append({"label": control["label"], "expect_failed_checks": declared, **result})
        rows.append({"id": case["id"], "kind": case["kind"], "correct": correct, "incorrect": scored_incorrect})
    return {
        "suite_id": suite.get("suite_id"),
        "k": k,
        "ok": not unexpected,
        "unexpected": unexpected,
        "summary": {"correct": summarize(corrects), "incorrect": summarize(incorrects)},
        "cases": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score incident-recall controls offline")
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE_PATH)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--k", type=int, default=DEFAULT_K)
    args = parser.parse_args(argv)

    report = run_controls(load_recall_suite(args.suite), k=args.k)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    correct = report["summary"]["correct"]
    print(f"suite={report['suite_id']} ok={report['ok']}")
    print(f"correct controls passed: {correct['cases_passed']}/{correct['cases_total']}")
    print(f"recall: {correct['recall']['numerator']}/{correct['recall']['denominator']}")
    print(f"abstention: {correct['abstention']['correct']}/{correct['abstention']['total']}")
    for item in report["unexpected"]:
        print(f"UNEXPECTED {json.dumps(item)}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
