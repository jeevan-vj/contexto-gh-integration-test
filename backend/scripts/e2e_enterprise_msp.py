#!/usr/bin/env python3
"""Seed and evaluate the Apex MSP enterprise fixture pack.

Creates two customer tenants (Harbour Bank, Metro Health) and three projects,
ingests scoped evidence, then runs recall + isolation queries.

Usage:
    cd backend
    source .venv/bin/activate
    python scripts/e2e_enterprise_msp.py --base-url http://127.0.0.1:8000 --fast
    python scripts/e2e_enterprise_msp.py --base-url http://127.0.0.1:8100 --skip-ingest --fast
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent.parent
SCENARIO_DIR = ROOT / "data" / "apex-msp-scenario"
MANIFEST_PATH = SCENARIO_DIR / "manifest.json"
EXPECTED_PATH = SCENARIO_DIR / "expected_queries.json"

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_JOB_TIMEOUT_S = 180.0
PENDING_JOB_STATUSES = frozenset({"queued", "running"})
KNOWN_JOB_STATUSES = PENDING_JOB_STATUSES | {"completed", "failed"}

Clock = Callable[[], float]
Sleep = Callable[[float], None]


def _header(text: str) -> None:
    print(f"\n{'=' * 64}\n  {text}\n{'=' * 64}")


def _ok(text: str) -> None:
    print(f"  ✓ {text}")


def _fail(text: str) -> None:
    print(f"  ✗ {text}")


def _warn(text: str) -> None:
    print(f"  ! {text}")


def _safe_json(r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError:
        return {"text": r.text[:500]}


def wait_for_health(
    client: httpx.Client,
    base_url: str,
    timeout_s: float = 90.0,
    *,
    clock: Clock = time.monotonic,
    sleep: Sleep = time.sleep,
) -> None:
    deadline = clock() + timeout_s
    while clock() < deadline:
        try:
            r = client.get(f"{base_url}/health")
            if r.status_code == 200:
                _ok(f"Backend healthy at {base_url}")
                return
        except httpx.HTTPError:
            pass
        sleep(1.0)
    raise RuntimeError(f"Backend not healthy at {base_url}/health")


def auth(client: httpx.Client, base_url: str, email: str, password: str, first_tenant: str) -> str:
    r = client.post(
        f"{base_url}/api/auth/register",
        json={"email": email, "password": password, "tenant_name": first_tenant},
    )
    if r.status_code == 409:
        r = client.post(f"{base_url}/api/auth/login", json={"email": email, "password": password})
    if r.status_code != 200:
        raise RuntimeError(f"Auth failed: {r.status_code} {r.text}")
    token = r.json()["access_token"]
    _ok(f"Authenticated {email}")
    return token


def ensure_tenant(client: httpx.Client, base_url: str, token: str, name: str) -> int:
    headers = {"Authorization": f"Bearer {token}"}
    tenants_resp = client.get(f"{base_url}/api/tenants", headers=headers)
    tenants_resp.raise_for_status()
    for tenant in tenants_resp.json():
        if tenant.get("name") == name:
            _ok(f"Using tenant_id={tenant['id']} name={name}")
            return int(tenant["id"])
    created = client.post(f"{base_url}/api/tenants", json={"name": name}, headers=headers)
    if created.status_code not in (200, 201):
        raise RuntimeError(f"Create tenant {name!r} failed: {created.status_code} {created.text}")
    tenant = created.json()
    _ok(f"Created tenant_id={tenant['id']} name={name}")
    return int(tenant["id"])


def ensure_project(
    client: httpx.Client,
    base_url: str,
    token: str,
    tenant_id: int,
    name: str,
    persona_prompt: str | None,
) -> int:
    headers = {"Authorization": f"Bearer {token}"}
    listed = client.get(f"{base_url}/api/tenants/{tenant_id}/projects", headers=headers)
    listed.raise_for_status()
    project = next((p for p in listed.json() if p["name"] == name), None)
    if project is None:
        created = client.post(
            f"{base_url}/api/tenants/{tenant_id}/projects",
            json={"name": name},
            headers=headers,
        )
        if created.status_code not in (200, 201):
            raise RuntimeError(f"Create project {name!r} failed: {created.status_code} {created.text}")
        project = created.json()
        _ok(f"Created project_id={project['id']} name={name}")
    else:
        _ok(f"Using project_id={project['id']} name={name}")
    project_id = int(project["id"])
    if persona_prompt:
        patched = client.patch(
            f"{base_url}/api/tenants/{tenant_id}/projects/{project_id}",
            json={"persona_prompt": persona_prompt},
            headers=headers,
        )
        if patched.status_code == 200:
            _ok(f"Set persona on {name}")
        else:
            _warn(f"Persona patch failed for {name}: {patched.status_code}")
    return project_id


def wait_job(
    client: httpx.Client,
    base_url: str,
    token: str,
    job_id: int,
    timeout_s: float = DEFAULT_JOB_TIMEOUT_S,
    *,
    clock: Clock = time.monotonic,
    sleep: Sleep = time.sleep,
    poll_interval_s: float = 1.0,
    initial_status: str | None = None,
) -> dict[str, Any]:
    """Poll one ingest job until it completes, fails or the deadline passes.

    Returns the last status body with ``job_id``, ``status``, ``events`` and
    ``reason``. ``reason`` is ``None`` only when the job completed.
    """
    headers = {"Authorization": f"Bearer {token}"}
    events: list[str] = [initial_status] if initial_status else []
    deadline = clock() + timeout_s
    last: dict[str, Any] = {}

    def outcome(status: str, reason: str | None, **extra: Any) -> dict[str, Any]:
        return {**last, **extra, "job_id": job_id, "status": status, "events": events, "reason": reason}

    while True:
        try:
            r = client.get(f"{base_url}/api/ingest/status/{job_id}", headers=headers)
        except httpx.HTTPError as exc:
            return outcome("error", f"status read failed: {type(exc).__name__}")
        if r.status_code != 200:
            return outcome("denied", f"status read HTTP {r.status_code}", http_status=r.status_code, body=_safe_json(r))
        body = _safe_json(r)
        if not isinstance(body, dict) or "status" not in body:
            events.append("")
            return outcome("unknown", "unreadable status body", body=body)
        last = body
        status = str(last.get("status") or "")
        events.append(status)
        if status == "completed":
            return outcome("completed", None)
        if status == "failed":
            return outcome("failed", "job failed")
        if status not in PENDING_JOB_STATUSES:
            return outcome("unknown", f"unknown job status {status!r}")
        if clock() >= deadline:
            return outcome("timeout", f"timed out after {timeout_s:g}s; last status {status}")
        sleep(poll_interval_s)


def finish_upload(
    client: httpx.Client,
    base_url: str,
    token: str,
    response: httpx.Response,
    *,
    clock: Clock = time.monotonic,
    sleep: Sleep = time.sleep,
    timeout_s: float = DEFAULT_JOB_TIMEOUT_S,
) -> dict[str, Any]:
    """Turn an upload response into a terminal job outcome."""
    body = _safe_json(response)
    if not isinstance(body, dict):
        body = {"body": body}
    if response.status_code != 200:
        return {**body, "status": "error", "events": [], "reason": f"upload HTTP {response.status_code}"}
    status = str(body.get("status") or "")
    if status == "completed":
        return {**body, "events": ["completed"], "reason": None}
    if status == "failed":
        return {**body, "events": ["failed"], "reason": "job failed"}
    if not status:
        return {**body, "status": "unknown", "events": [status], "reason": "unreadable upload body"}
    if status not in PENDING_JOB_STATUSES:
        return {**body, "status": "unknown", "events": [status], "reason": f"unknown job status {status!r}"}
    if not body.get("job_id"):
        return {**body, "status": "error", "events": [status], "reason": "pending response without job_id"}
    try:
        job_id = int(body["job_id"])
    except (TypeError, ValueError):
        return {**body, "status": "error", "events": [status], "reason": f"invalid job_id {body['job_id']!r}"}
    return wait_job(
        client,
        base_url,
        token,
        job_id,
        timeout_s,
        clock=clock,
        sleep=sleep,
        initial_status=status,
    )


def upload_fixture(
    client: httpx.Client,
    base_url: str,
    token: str,
    row: dict[str, Any],
    tenant_id: int,
    project_id: int,
) -> httpx.Response:
    path = ROOT / row["path"]
    headers = {"Authorization": f"Bearer {token}"}
    data = {"tenant_id": str(tenant_id), "project_id": str(project_id)}
    kind = row["kind"]
    if kind == "source_code":
        repo_name = row.get("repo_name") or "repo"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(path, arcname=f"{repo_name}/{path.name}")
        return client.post(
            f"{base_url}/api/ingest/source-code",
            data={**data, "repo_name": repo_name},
            files={"file": (f"{repo_name}.zip", buf.getvalue(), "application/zip")},
            headers=headers,
            timeout=180.0,
        )
    routes = {"document": ("documents", "text/markdown"), "email": ("emails", "message/rfc822")}
    if kind not in routes:
        raise RuntimeError(f"Unknown ingest kind {kind}")
    route, content_type = routes[kind]
    with path.open("rb") as handle:
        return client.post(
            f"{base_url}/api/ingest/{route}",
            data=data,
            files={"file": (path.name, handle, content_type)},
            headers=headers,
            timeout=180.0,
        )


def ingest_coverage(manifest_rows: list[dict[str, Any]], results: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare ingest results to manifest entries keyed by path and scope."""

    def key(item: dict[str, Any]) -> tuple[str, str, str]:
        return (item["path"], item["tenant_key"], item["project_key"])

    expected_keys = [key(row) for row in manifest_rows]
    expected_set = set(expected_keys)
    seen: set[tuple[str, str, str]] = set()
    duplicates: list[str] = []
    unexpected: list[str] = []
    incomplete: list[dict[str, Any]] = []
    completed = 0
    for item in results:
        item_key = key(item)
        if item_key not in expected_set:
            unexpected.append(item["path"])
            continue
        if item_key in seen:
            duplicates.append(item["path"])
            continue
        seen.add(item_key)
        body = item.get("body") or {}
        if ingest_completed(item):
            completed += 1
        else:
            incomplete.append({"path": item["path"], "status": body.get("status"), "reason": body.get("reason")})
    missing = [k[0] for k in expected_keys if k not in seen]
    return {
        "expected": len(expected_keys),
        "completed": completed,
        "missing": missing,
        "duplicates": duplicates,
        "unexpected": unexpected,
        "incomplete": incomplete,
        "ok": completed == len(expected_keys) and not (missing or duplicates or unexpected or incomplete),
    }


def chat_sse(
    client: httpx.Client,
    base_url: str,
    token: str,
    tenant_id: int,
    project_id: int,
    query: str,
    agent_mode: str,
    model_id: str | None,
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"}
    payload: dict[str, Any] = {
        "message": query,
        "tenant_id": tenant_id,
        "project_id": project_id,
        "agent_mode": agent_mode,
    }
    if model_id:
        payload["model_id"] = model_id
    try:
        r = client.post(
            f"{base_url}/api/chat",
            json=payload,
            headers=headers,
            timeout=httpx.Timeout(30.0, read=240.0),
        )
    except httpx.TimeoutException as exc:
        return {
            "ok": False,
            "http_status": 0,
            "error": f"timeout: {exc}",
            "answer": "",
            "citations": [],
        }
    if r.status_code != 200:
        return {
            "ok": False,
            "http_status": r.status_code,
            "error": r.text[:800],
            "answer": "",
            "citations": [],
        }

    answer_parts: list[str] = []
    final_answer: str | None = None
    citations: list[dict[str, Any]] = []
    errors: list[str] = []
    for line in r.text.split("\n"):
        if not line.startswith("data:"):
            continue
        try:
            event = json.loads(line[5:])
        except json.JSONDecodeError:
            continue
        etype = event.get("type")
        event_payload = event.get("payload") or {}
        if etype == "token":
            answer_parts.append(event_payload.get("text") or "")
        elif etype == "citation":
            citations.append(event_payload)
        elif etype == "done":
            value = event_payload.get("answer", "".join(answer_parts))
            final_answer = value.strip() if isinstance(value, str) else ""
        elif etype == "error":
            errors.append(str(event_payload.get("message") or event_payload))

    if not final_answer:
        errors.append("Missing or empty final answer")
    return {
        "ok": not errors,
        "http_status": 200,
        "error": "; ".join(errors) if errors else None,
        "answer": final_answer or "",
        "citations": citations,
        "tenant_id": tenant_id,
        "project_id": project_id,
    }


def evaluate_query(case: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    answer = re.sub(r"\s+", " ", (result.get("answer") or "").replace("`", "").replace("**", "")).strip()
    citations = result.get("citations") or []
    keywords = case.get("expect_any_keywords") or []
    keyword_hits = [k for k in keywords if k.lower() in answer.lower()]
    missing_patterns = [p for p in case.get("expect_patterns", []) if not re.search(p, answer, re.IGNORECASE)]
    keyword_pass = bool(answer) and not missing_patterns and (not keywords or bool(keyword_hits))

    sources = {
        Path(c.get("file_path") or c.get("source_name") or "").name
        for c in citations
        if not case.get("expect_source_type") or c.get("source_type") == case["expect_source_type"]
    }
    groups = case.get("expect_source_groups", [])
    citation_hits = sorted({name for group in groups for name in group if name in sources})
    citation_pass = bool(groups) and all(sources.intersection(group) for group in groups)
    if case.get("expect_abstention"):
        keyword_pass = bool(re.fullmatch(
            r"(?:I don't have enough information in the knowledge base to answer this question\."
            r"(?: Please try rephrasing your question or contact support for further assistance\.)?"
            r"|(?:No relevant|Insufficient) evidence(?: found)?\.?)", answer, re.IGNORECASE,
        ))
        citation_pass = not citations

    haystack = f"{answer} {json.dumps(citations, ensure_ascii=False)}".lower()
    forbid = case.get("forbid_keywords") or []
    forbid_hits = [k for k in forbid if k.lower() in haystack]
    scope_matches = all(
        str(c.get(key)) == str(result[key])
        for c in citations
        for key in ("tenant_id", "project_id")
        if key in result
    )
    isolation_pass = scope_matches and not forbid_hits
    overall = bool(result.get("ok")) and keyword_pass and citation_pass and isolation_pass
    return {
        "id": case["id"],
        "agent_mode": case["agent_mode"],
        "passed": overall,
        "keyword_pass": keyword_pass,
        "citation_pass": citation_pass,
        "isolation_pass": isolation_pass,
        "keyword_hits": keyword_hits,
        "missing_patterns": missing_patterns,
        "citation_hits": citation_hits,
        "scope_matches": scope_matches,
        "forbid_hits": forbid_hits,
        "citation_count": len(result.get("citations") or []),
        "answer_preview": (result.get("answer") or "")[:400],
        "error": result.get("error"),
        "http_status": result.get("http_status"),
    }


def ingest_completed(item: dict[str, Any]) -> bool:
    return item.get("status") == 200 and (item.get("body") or {}).get("status") == "completed"


def run_passed(ingest_ok: int, ingest_total: int, query_ok: int, query_total: int) -> bool:
    return ingest_ok == ingest_total and query_ok == query_total and (ingest_total + query_total > 0)


def resolve_scope(
    case: dict[str, Any],
    tenant_ids: dict[str, int],
    project_ids: dict[tuple[str, str], int],
) -> tuple[int, int]:
    tenant_id = tenant_ids[case["tenant_key"]]
    project_id = project_ids[(case["tenant_key"], case["project_key"])]
    return tenant_id, project_id


def run(
    client: httpx.Client,
    *,
    base_url: str,
    manifest: dict[str, Any],
    expected: dict[str, Any],
    skip_ingest: bool,
    skip_queries: bool,
    fast: bool,
    model_id: str | None,
    clock: Clock = time.monotonic,
    sleep: Sleep = time.sleep,
    job_timeout_s: float = DEFAULT_JOB_TIMEOUT_S,
) -> tuple[dict[str, Any], int]:
    """Seed and query the scenario. Queries start only after every ingest job completed."""
    user = manifest["user"]
    first_tenant = next(t["name"] for t in manifest["tenants"] if t["key"] == "harbour-bank")
    report: dict[str, Any] = {
        "started_at": datetime.now(UTC).isoformat(),
        "scenario": expected["scenario_id"],
        "base_url": base_url,
        "ingest": [],
        "coverage": None,
        "queries_blocked": None,
        "queries": [],
        "scope": {},
        "summary": {},
    }

    _header("Apex MSP enterprise scenario")
    wait_for_health(client, base_url, clock=clock, sleep=sleep)
    token = auth(client, base_url, user["email"], user["password"], first_tenant)
    tenant_ids: dict[str, int] = {}
    for tenant in manifest["tenants"]:
        tenant_ids[tenant["key"]] = ensure_tenant(client, base_url, token, tenant["name"])
    project_ids: dict[tuple[str, str], int] = {}
    for project in manifest["projects"]:
        key = (project["tenant_key"], project["key"])
        project_ids[key] = ensure_project(
            client,
            base_url,
            token,
            tenant_ids[project["tenant_key"]],
            project["name"],
            project.get("persona_prompt"),
        )
    report["scope"] = {
        "tenants": tenant_ids,
        "projects": {f"{t}:{p}": pid for (t, p), pid in project_ids.items()},
    }

    if skip_ingest:
        _warn("Skipping ingest (--skip-ingest)")
    else:
        _header("Ingest customer-scoped fixtures")
        for row in manifest["ingest"]:
            tenant_id = tenant_ids[row["tenant_key"]]
            project_id = project_ids[(row["tenant_key"], row["project_key"])]
            try:
                response = upload_fixture(client, base_url, token, row, tenant_id, project_id)
            except httpx.HTTPError as exc:
                http_status = 0
                body = {"status": "error", "events": [], "reason": f"upload failed: {type(exc).__name__}"}
            else:
                http_status = response.status_code
                body = finish_upload(
                    client, base_url, token, response, clock=clock, sleep=sleep, timeout_s=job_timeout_s
                )
            result = {
                "path": row["path"],
                "kind": row["kind"],
                "tenant_key": row["tenant_key"],
                "project_key": row["project_key"],
                "status": http_status,
                "body": body,
            }
            if row["kind"] == "source_code":
                result["repo"] = row.get("repo_name") or "repo"
            report["ingest"].append(result)
            label = f"{row['kind']} {Path(row['path']).name} ({row['tenant_key']}/{row['project_key']})"
            if ingest_completed(result):
                _ok(label)
            else:
                _fail(f"{label}: {body.get('status')} {body.get('reason')}")
        coverage = ingest_coverage(manifest["ingest"], report["ingest"])
        report["coverage"] = coverage
        if not coverage["ok"]:
            report["queries_blocked"] = (
                f"ingest incomplete: {coverage['completed']}/{coverage['expected']} completed; "
                f"missing={len(coverage['missing'])} duplicates={len(coverage['duplicates'])} "
                f"unexpected={len(coverage['unexpected'])} incomplete={len(coverage['incomplete'])}"
            )

    if report["queries_blocked"]:
        _fail(f"Queries not started: {report['queries_blocked']}")
        expected_queries = []
    elif skip_queries:
        _warn("Skipping queries (--skip-queries)")
        expected_queries = []
    else:
        expected_queries = expected["queries"]
        _header("Recall + isolation queries")
    for case in expected_queries:
        print(f"\n  → {case['id']} [{case['agent_mode']}] {case['tenant_key']}/{case['project_key']}")
        tenant_id, project_id = resolve_scope(case, tenant_ids, project_ids)
        mode = "pipeline" if fast else case["agent_mode"]
        result = chat_sse(client, base_url, token, tenant_id, project_id, case["query"], mode, model_id)
        ev = evaluate_query({**case, "agent_mode": mode}, result)
        report["queries"].append({**ev, "query": case["query"], "raw_citations": result.get("citations")})
        if ev["passed"]:
            _ok(f"PASS keywords={ev['keyword_hits']} isolation={ev['isolation_pass']}")
        else:
            _fail(
                f"FAIL kw={ev['keyword_pass']} cit={ev['citation_pass']} iso={ev['isolation_pass']} "
                f"forbid={ev['forbid_hits']} err={ev['error']} preview={ev['answer_preview'][:160]!r}"
            )

    ingest_ok = sum(ingest_completed(item) for item in report["ingest"])
    ingest_total = len(report["ingest"])
    q_ok = sum(1 for query in report["queries"] if query.get("passed"))
    q_total = len(report["queries"])
    isolation_ok = sum(1 for query in report["queries"] if query.get("isolation_pass"))
    coverage_ok = skip_ingest or bool(report["coverage"] and report["coverage"]["ok"])
    report["summary"] = {
        "ingest_passed": ingest_ok,
        "ingest_total": ingest_total,
        "coverage_ok": coverage_ok,
        "queries_passed": q_ok,
        "queries_total": q_total,
        "isolation_passed": isolation_ok,
    }
    report["finished_at"] = datetime.now(UTC).isoformat()
    passed = coverage_ok and not report["queries_blocked"] and run_passed(ingest_ok, ingest_total, q_ok, q_total)
    return report, 0 if passed else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Daily :8000 or isolated :8100")
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "eval" / "enterprise-msp-last-run.json")
    parser.add_argument("--skip-ingest", action="store_true")
    parser.add_argument("--skip-queries", action="store_true")
    parser.add_argument("--fast", action="store_true", help="Force agent_mode=pipeline for all queries")
    parser.add_argument("--model-id", default=None)
    parser.add_argument(
        "--job-timeout",
        type=float,
        default=DEFAULT_JOB_TIMEOUT_S,
        help="Seconds to wait for each ingest job before failing the run",
    )
    args = parser.parse_args()

    manifest = json.loads(MANIFEST_PATH.read_text())
    expected = json.loads(EXPECTED_PATH.read_text())
    with httpx.Client(timeout=60.0) as client:
        report, code = run(
            client,
            base_url=args.base_url,
            manifest=manifest,
            expected=expected,
            skip_ingest=args.skip_ingest,
            skip_queries=args.skip_queries,
            fast=args.fast,
            model_id=args.model_id,
            job_timeout_s=args.job_timeout,
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2))
    summary = report["summary"]
    _header("Summary")
    print(f"  Ingest: {summary['ingest_passed']}/{summary['ingest_total']} (coverage ok={summary['coverage_ok']})")
    if report["queries_blocked"]:
        print(f"  Queries blocked: {report['queries_blocked']}")
    print(f"  Queries: {summary['queries_passed']}/{summary['queries_total']}")
    print(f"  Isolation: {summary['isolation_passed']}/{summary['queries_total']}")
    print(f"  Report: {args.out}")
    print(f"  UI: {args.base_url.replace(':8000', ':3000').replace(':8100', ':3100')}")
    return code


if __name__ == "__main__":
    sys.exit(main())
