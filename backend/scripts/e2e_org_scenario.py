#!/usr/bin/env python3
"""
End-to-end org scenario: multi-source memory → NL Q&A → agent modes → gap probes.

Scenario fixtures: ../../data/shopmax-org-scenario (+ ecommerce-kb / ecommerce-src)

Usage:
    cd backend
    source .venv/bin/activate
    # infra + backend must be up
    python scripts/e2e_org_scenario.py
    python scripts/e2e_org_scenario.py --out ../docs/eval/org-scenario-last-run.json
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

BASE_URL = "http://localhost:8000"
ROOT = Path(__file__).resolve().parent.parent.parent
SCENARIO_DIR = ROOT / "data" / "shopmax-org-scenario"
ECOMMERCE_KB = ROOT / "data" / "ecommerce-kb"
ECOMMERCE_SRC = ROOT / "data" / "ecommerce-src"
EXPECTED_PATH = SCENARIO_DIR / "expected_queries.json"

EMAIL = "org-scenario@shopmax.com"
PASSWORD = "org-scenario-pass-2026"
TENANT_NAME = "ShopMax Org Scenario"
PROJECT_NAME = "Checkout Platform"


def _header(text: str) -> None:
    print(f"\n{'=' * 64}\n  {text}\n{'=' * 64}")


def _ok(text: str) -> None:
    print(f"  ✓ {text}")


def _fail(text: str) -> None:
    print(f"  ✗ {text}")


def _warn(text: str) -> None:
    print(f"  ! {text}")


def wait_for_health(client: httpx.Client, timeout_s: float = 90.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            r = client.get(f"{BASE_URL}/health")
            if r.status_code == 200:
                _ok("Backend healthy")
                return
        except httpx.HTTPError:
            pass
        time.sleep(1.0)
    raise RuntimeError(f"Backend not healthy at {BASE_URL}/health")


def auth(client: httpx.Client) -> tuple[str, int]:
    """Register/login, then resolve tenant via /api/tenants (AUTH_DISABLED-safe)."""
    r = client.post(
        f"{BASE_URL}/api/auth/register",
        json={"email": EMAIL, "password": PASSWORD, "tenant_name": TENANT_NAME},
    )
    if r.status_code == 409:
        r = client.post(f"{BASE_URL}/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    if r.status_code != 200:
        raise RuntimeError(f"Auth failed: {r.status_code} {r.text}")
    token = r.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Prefer /api/tenants: under AUTH_DISABLED, /me lists only the first DB user's memberships.
    tenants_resp = client.get(f"{BASE_URL}/api/tenants", headers=headers)
    tenants_resp.raise_for_status()
    tenants = tenants_resp.json()
    tenant = next((t for t in tenants if t.get("name") == TENANT_NAME), None)
    if tenant is None:
        created = client.post(
            f"{BASE_URL}/api/tenants",
            json={"name": TENANT_NAME},
            headers=headers,
        )
        if created.status_code in (200, 201):
            tenant = created.json()
            _ok(f"Created tenant_id={tenant['id']} name={tenant['name']}")
        else:
            if not tenants:
                raise RuntimeError(f"No tenants available and create failed: {created.status_code} {created.text}")
            tenant = tenants[0]
            _warn(
                f"Could not create {TENANT_NAME!r} ({created.status_code}); "
                f"using tenant_id={tenant['id']} name={tenant.get('name')}"
            )
    else:
        _ok(f"Authenticated tenant_id={tenant['id']} name={tenant['name']}")
    return token, int(tenant["id"])


def ensure_project(client: httpx.Client, token: str, tenant_id: int) -> int:
    headers = {"Authorization": f"Bearer {token}"}
    r = client.get(f"{BASE_URL}/api/tenants/{tenant_id}/projects", headers=headers)
    r.raise_for_status()
    for p in r.json():
        if p["name"] == PROJECT_NAME:
            _ok(f"Using existing project_id={p['id']}")
            return int(p["id"])
    r = client.post(
        f"{BASE_URL}/api/tenants/{tenant_id}/projects",
        json={"name": PROJECT_NAME},
        headers=headers,
    )
    if r.status_code not in (200, 201):
        raise RuntimeError(f"Create project failed: {r.status_code} {r.text}")
    project_id = int(r.json()["id"])
    _ok(f"Created project_id={project_id}")
    return project_id


def ingest_document(
    client: httpx.Client,
    token: str,
    tenant_id: int,
    project_id: int,
    path: Path,
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"}
    with path.open("rb") as f:
        r = client.post(
            f"{BASE_URL}/api/ingest/documents",
            data={"tenant_id": str(tenant_id), "project_id": str(project_id)},
            files={"file": (path.name, f, "text/markdown")},
            headers=headers,
            timeout=120.0,
        )
    return {"path": str(path.relative_to(ROOT)), "status": r.status_code, "body": _safe_json(r)}


def ingest_email(
    client: httpx.Client,
    token: str,
    tenant_id: int,
    project_id: int,
    path: Path,
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"}
    with path.open("rb") as f:
        r = client.post(
            f"{BASE_URL}/api/ingest/emails",
            data={"tenant_id": str(tenant_id), "project_id": str(project_id)},
            files={"file": (path.name, f, "message/rfc822")},
            headers=headers,
            timeout=120.0,
        )
    return {"path": str(path.relative_to(ROOT)), "status": r.status_code, "body": _safe_json(r)}


def ingest_source_zip(
    client: httpx.Client,
    token: str,
    tenant_id: int,
    project_id: int,
    src_dir: Path,
    repo_name: str,
) -> dict[str, Any]:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in src_dir.rglob("*"):
            if f.is_file():
                zf.write(f, arcname=f"{repo_name}/{f.relative_to(src_dir).as_posix()}")
    buf.seek(0)
    headers = {"Authorization": f"Bearer {token}"}
    r = client.post(
        f"{BASE_URL}/api/ingest/source-code",
        data={"tenant_id": str(tenant_id), "project_id": str(project_id), "repo_name": repo_name},
        files={"file": (f"{repo_name}.zip", buf.getvalue(), "application/zip")},
        headers=headers,
        timeout=180.0,
    )
    return {"repo": repo_name, "status": r.status_code, "body": _safe_json(r)}


def _safe_json(r: httpx.Response) -> Any:
    try:
        return r.json()
    except Exception:
        return {"text": r.text[:500]}


def collect_ingest_files() -> list[Path]:
    files: list[Path] = []
    for sub in ("knowledge", "tickets", "github", "pipelines", "chat"):
        files.extend(sorted((SCENARIO_DIR / sub).glob("*.md")))
    files.extend(sorted(ECOMMERCE_KB.glob("*.md")))
    return files


def chat_sse(
    client: httpx.Client,
    token: str,
    tenant_id: int,
    project_id: int,
    query: str,
    agent_mode: str,
    model_id: str | None = "llama3.2:1b",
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
            f"{BASE_URL}/api/chat",
            json=payload,
            headers=headers,
            timeout=httpx.Timeout(30.0, read=180.0),
        )
    except httpx.TimeoutException as exc:
        return {
            "ok": False,
            "http_status": 0,
            "error": f"timeout: {exc}",
            "answer": "",
            "citations": [],
            "agent_mode": None,
            "mode_summary": None,
        }
    if r.status_code != 200:
        return {
            "ok": False,
            "http_status": r.status_code,
            "error": r.text[:800],
            "answer": "",
            "citations": [],
            "agent_mode": None,
            "mode_summary": None,
        }

    answer_parts: list[str] = []
    citations: list[dict[str, Any]] = []
    agent_mode_out: str | None = None
    mode_summary: dict[str, Any] | None = None
    errors: list[str] = []

    for line in r.text.split("\n"):
        if not line.startswith("data: "):
            continue
        try:
            event = json.loads(line[6:])
        except json.JSONDecodeError:
            continue
        etype = event.get("type")
        payload = event.get("payload") or {}
        if etype == "token":
            answer_parts.append(payload.get("text") or "")
        elif etype == "citation":
            citations.append(payload)
        elif etype == "done":
            agent_mode_out = payload.get("agent_mode") or agent_mode_out
            mode_summary = payload.get("mode_summary") or mode_summary
            if payload.get("answer") and not answer_parts:
                answer_parts.append(str(payload["answer"]))
        elif etype == "error":
            errors.append(str(payload.get("message") or payload))

    answer = "".join(answer_parts).strip()
    return {
        "ok": not errors and bool(answer),
        "http_status": 200,
        "error": "; ".join(errors) if errors else None,
        "answer": answer,
        "citations": citations,
        "agent_mode": agent_mode_out,
        "mode_summary": mode_summary,
    }


def evaluate_query(case: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    answer = (result.get("answer") or "").lower()
    citation_blob = " ".join(
        f"{c.get('source_name', '')} {c.get('snippet', '')} {c.get('source_type', '')}".lower()
        for c in result.get("citations") or []
    )
    keywords = case.get("expect_any_keywords") or []
    keyword_hits = [k for k in keywords if k.lower() in answer or k.lower() in citation_blob]
    cit_needles = case.get("expect_citation_substrings") or []
    citation_hits = [n for n in cit_needles if n.lower() in citation_blob or n.lower() in answer]

    keyword_pass = bool(keyword_hits) if keywords else bool(answer)
    # Soft citation check: pass if answer grounded by keywords even if citation metadata is thin
    citation_pass = bool(citation_hits) or (bool(result.get("citations")) and keyword_pass)
    mode_pass = (result.get("agent_mode") in (None, case["agent_mode"])) or result.get("agent_mode") == case["agent_mode"]
    overall = bool(result.get("ok")) and keyword_pass and citation_pass

    return {
        "id": case["id"],
        "agent_mode": case["agent_mode"],
        "passed": overall,
        "keyword_pass": keyword_pass,
        "citation_pass": citation_pass,
        "mode_pass": mode_pass,
        "keyword_hits": keyword_hits,
        "citation_hits": citation_hits,
        "citation_count": len(result.get("citations") or []),
        "answer_preview": (result.get("answer") or "")[:400],
        "error": result.get("error"),
        "http_status": result.get("http_status"),
        "mode_summary_keys": sorted((result.get("mode_summary") or {}).keys()),
    }


def probe_gaps(client: httpx.Client, token: str) -> list[dict[str, Any]]:
    headers = {"Authorization": f"Bearer {token}"}
    results: list[dict[str, Any]] = []

    # 1) Pipeline connector presence
    catalog = client.get(f"{BASE_URL}/api/connectors/catalog", headers=headers)
    catalog_ids: list[str] = []
    if catalog.status_code == 200:
        items = catalog.json()
        if isinstance(items, list):
            catalog_ids = [str(i.get("id") or i.get("connector_id") or "") for i in items]
        elif isinstance(items, dict):
            nested = items.get("connectors") or items.get("items") or []
            catalog_ids = [str(i.get("id") or "") for i in nested]
    pipeline_ids = [c for c in catalog_ids if any(x in c.lower() for x in ("pipeline", "actions", "ci", "build"))]
    results.append(
        {
            "id": "gap-pipeline-connector",
            "status": "missing" if not pipeline_ids else "present",
            "detail": f"catalog_ids={catalog_ids}; pipeline_like={pipeline_ids}",
            "end_goal_impact": "CI/CD failure evidence cannot sync natively; fixtures only as documents",
        }
    )

    # 2) Automations event catalog / write-back expectations (static knowledge encoded)
    results.append(
        {
            "id": "gap-auto-sort-ticket",
            "status": "missing",
            "detail": "No API to auto-label, prioritize, assign, or transition Jira/ADO/GitHub issues from agent output",
            "end_goal_impact": "Issues are not sorted automatically; humans still triage in the tracker",
        }
    )
    results.append(
        {
            "id": "gap-auto-resolve",
            "status": "partial",
            "detail": "Webhook→automation→AgentRun is advisory; POST /api/incident-memory/.../approve optional Jira comment only",
            "end_goal_impact": "Resolution memory works after human approve; unattended resolve blocked by design (IA1)",
        }
    )
    results.append(
        {
            "id": "gap-fixture-source-types",
            "status": "partial",
            "detail": "This E2E uploads markdown/email/zip via ingest APIs → source_type document|email|source_code",
            "end_goal_impact": "Citation types won't show jira_issue/slack_message unless live connectors sync",
        }
    )

    # 3) Soft probe: automations list endpoint exists
    auto = client.get(f"{BASE_URL}/api/automations?tenant_id=1", headers=headers)
    results.append(
        {
            "id": "gap-automation-api-reachable",
            "status": "ok" if auto.status_code in (200, 403, 422) else "broken",
            "detail": f"GET /api/automations → {auto.status_code}",
            "end_goal_impact": "Advisory automation platform exists; write actions remain human-gated",
        }
    )
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "eval" / "org-scenario-last-run.json")
    parser.add_argument("--skip-ingest", action="store_true")
    parser.add_argument("--fast", action="store_true", help="Force agent_mode=pipeline for all queries")
    parser.add_argument("--tenant-id", type=int, default=None)
    parser.add_argument("--project-id", type=int, default=None)
    args = parser.parse_args()

    expected = json.loads(EXPECTED_PATH.read_text())
    report: dict[str, Any] = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "scenario": expected["scenario_id"],
        "ingest": [],
        "queries": [],
        "gaps": [],
        "summary": {},
    }

    _header("ShopMax Org Scenario E2E")
    with httpx.Client(timeout=60.0) as client:
        wait_for_health(client)
        token, tenant_id = auth(client)
        if args.tenant_id is not None:
            tenant_id = args.tenant_id
            _warn(f"Overriding tenant_id={tenant_id}")
        project_id = args.project_id if args.project_id is not None else ensure_project(client, token, tenant_id)
        if args.project_id is not None:
            _warn(f"Overriding project_id={project_id}")
        report["tenant_id"] = tenant_id
        report["project_id"] = project_id

        if not args.skip_ingest:
            _header("Ingest multi-source fixtures")
            for path in collect_ingest_files():
                row = ingest_document(client, token, tenant_id, project_id, path)
                report["ingest"].append(row)
                if row["status"] == 200:
                    _ok(f"doc {path.name}")
                else:
                    _fail(f"doc {path.name}: {row['status']} {row['body']}")

            for path in sorted((SCENARIO_DIR / "email").glob("*.eml")):
                row = ingest_email(client, token, tenant_id, project_id, path)
                report["ingest"].append(row)
                if row["status"] == 200:
                    _ok(f"email {path.name}")
                else:
                    _fail(f"email {path.name}: {row['status']} {row['body']}")

            src_row = ingest_source_zip(
                client, token, tenant_id, project_id, ECOMMERCE_SRC, "shopmax-checkout-platform"
            )
            report["ingest"].append(src_row)
            if src_row["status"] == 200:
                _ok("source-code zip shopmax-checkout-platform")
            else:
                _fail(f"source-code: {src_row['status']} {src_row['body']}")

            # Brief settle for async embedding jobs if any
            time.sleep(2.0)
        else:
            _warn("Skipping ingest (--skip-ingest)")

        _header("Natural-language + agent-mode queries")
        for case in expected["queries"]:
            print(f"\n  → {case['id']} [{case['agent_mode']}]")
            mode = "pipeline" if args.fast else case["agent_mode"]
            result = chat_sse(client, token, tenant_id, project_id, case["query"], mode)
            ev = evaluate_query(case, result)
            report["queries"].append({**ev, "query": case["query"], "raw_citations": result.get("citations")})
            if ev["passed"]:
                _ok(f"PASS keywords={ev['keyword_hits']} citations={ev['citation_count']}")
            else:
                _fail(
                    f"FAIL kw={ev['keyword_pass']} cit={ev['citation_pass']} "
                    f"err={ev['error']} preview={ev['answer_preview'][:160]!r}"
                )

        _header("Gap probes vs end goal")
        gaps = probe_gaps(client, token)
        report["gaps"] = gaps
        for g in gaps:
            print(f"  • {g['id']}: {g['status']} — {g['detail'][:120]}")

    ingest_ok = sum(1 for i in report["ingest"] if i.get("status") == 200)
    ingest_total = len(report["ingest"])
    q_ok = sum(1 for q in report["queries"] if q.get("passed"))
    q_total = len(report["queries"])
    report["summary"] = {
        "ingest_passed": ingest_ok,
        "ingest_total": ingest_total,
        "queries_passed": q_ok,
        "queries_total": q_total,
        "gaps_missing": sum(1 for g in report["gaps"] if g.get("status") == "missing"),
        "gaps_partial": sum(1 for g in report["gaps"] if g.get("status") == "partial"),
        "end_goal_nl_qa": "capable" if q_ok >= max(1, q_total - 1) else "weak",
        "end_goal_auto_sort_resolve": "missing",
    }
    report["finished_at"] = datetime.now(timezone.utc).isoformat()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2))
    _header("Summary")
    print(f"  Ingest: {ingest_ok}/{ingest_total}")
    print(f"  Queries: {q_ok}/{q_total}")
    print(f"  Gaps missing/partial: {report['summary']['gaps_missing']}/{report['summary']['gaps_partial']}")
    print(f"  Report: {args.out}")

    # Non-zero if majority of query checks fail
    return 0 if q_ok >= max(1, (q_total + 1) // 2) else 1


if __name__ == "__main__":
    sys.exit(main())
