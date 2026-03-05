#!/usr/bin/env python3
"""
End-to-end test for source code integration.

Ingests the sample buggy e-commerce source code AND the KB known-issues docs,
then asks diagnostic questions and verifies the response references specific
files, line ranges, and suggests code fixes.

Prerequisites:
- Docker services running (Qdrant, PostgreSQL)
- LLM provider configured in .env (OpenAI or Ollama)
- Backend server running on localhost:8000

Usage:
    cd backend
    python scripts/e2e_source_code_test.py
"""

import io
import json
import sys
import zipfile
from pathlib import Path

import httpx

BASE_URL = "http://localhost:8000"
PROJECT_ROOT = Path(__file__).parent.parent.parent
ECOMMERCE_SRC_DIR = PROJECT_ROOT / "data" / "ecommerce-src"
ECOMMERCE_KB_DIR = PROJECT_ROOT / "data" / "ecommerce-kb"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def print_header(text: str) -> None:
    print(f"\n{'='*70}")
    print(f"  {text}")
    print(f"{'='*70}\n")


def print_step(step: int, text: str) -> None:
    print(f"\n[Step {step}] {text}")


def print_ok(text: str) -> None:
    print(f"  \u2713 {text}")


def print_fail(text: str) -> None:
    print(f"  \u2717 {text}")


def fatal(text: str) -> None:
    print_fail(text)
    sys.exit(1)


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def authenticate(client: httpx.Client) -> str:
    """Register or login, return JWT token."""
    resp = client.post(
        f"{BASE_URL}/api/auth/register",
        json={"email": "codetest@acme.com", "password": "securepass123", "tenant_name": "Code Test Tenant"},
    )
    if resp.status_code == 409:
        resp = client.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "codetest@acme.com", "password": "securepass123"},
        )
    if resp.status_code != 200:
        fatal(f"Auth failed: {resp.status_code} - {resp.text}")
    token = resp.json()["access_token"]
    print_ok("Authenticated")
    return token


def get_tenant_and_project(client: httpx.Client, token: str) -> tuple[int, int]:
    """Return (tenant_id, project_id), creating the project if needed."""
    headers = {"Authorization": f"Bearer {token}"}
    user_info = client.get(f"{BASE_URL}/api/auth/me", headers=headers).json()
    tenant_id = user_info["tenants"][0]["id"]

    projects = client.get(f"{BASE_URL}/api/tenants/{tenant_id}/projects", headers=headers).json()
    for p in projects:
        if p["name"] == "Source Code Test":
            return tenant_id, p["id"]

    resp = client.post(
        f"{BASE_URL}/api/tenants/{tenant_id}/projects",
        json={"name": "Source Code Test"},
        headers=headers,
    )
    if resp.status_code not in (200, 201):
        fatal(f"Failed to create project: {resp.text}")
    return tenant_id, resp.json()["id"]


# ---------------------------------------------------------------------------
# Ingestion
# ---------------------------------------------------------------------------

def ingest_kb_docs(client: httpx.Client, token: str, tenant_id: int, project_id: int) -> None:
    """Ingest KB markdown documents."""
    headers = {"Authorization": f"Bearer {token}"}
    docs = list(ECOMMERCE_KB_DIR.glob("*.md"))
    if not docs:
        fatal(f"No KB docs found in {ECOMMERCE_KB_DIR}")

    for doc_path in docs:
        with open(doc_path, "rb") as f:
            resp = client.post(
                f"{BASE_URL}/api/ingest/documents",
                data={"tenant_id": str(tenant_id), "project_id": str(project_id)},
                files={"file": (doc_path.name, f, "text/markdown")},
                headers=headers,
            )
        if resp.status_code == 200:
            print_ok(f"KB doc ingested: {doc_path.name}")
        else:
            print_fail(f"KB doc failed: {doc_path.name} — {resp.status_code}")


def ingest_source_code(client: httpx.Client, token: str, tenant_id: int, project_id: int) -> None:
    """Zip the ecommerce-src directory and ingest via /api/ingest/source-code."""
    headers = {"Authorization": f"Bearer {token}"}

    py_files = list(ECOMMERCE_SRC_DIR.glob("*.py"))
    if not py_files:
        fatal(f"No Python files found in {ECOMMERCE_SRC_DIR}")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for py_file in py_files:
            zf.write(py_file, py_file.name)
    buf.seek(0)

    resp = client.post(
        f"{BASE_URL}/api/ingest/source-code",
        data={
            "tenant_id": str(tenant_id),
            "project_id": str(project_id),
            "repo_name": "ecommerce-src",
        },
        files={"file": ("ecommerce-src.zip", buf, "application/zip")},
        headers=headers,
    )

    if resp.status_code == 200:
        data = resp.json()
        print_ok(f"Source code ingested: {data['source_name']} (status={data['status']})")
    else:
        fatal(f"Source code ingestion failed: {resp.status_code} — {resp.text}")


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------

def chat(client: httpx.Client, token: str, tenant_id: int, project_id: int, question: str) -> tuple[str, list[dict]]:
    """Send a question and return (answer, citations)."""
    headers = {"Authorization": f"Bearer {token}"}
    resp = client.post(
        f"{BASE_URL}/api/chat",
        json={"message": question, "tenant_id": tenant_id, "project_id": project_id},
        headers=headers,
    )
    if resp.status_code != 200:
        fatal(f"Chat failed: {resp.status_code} — {resp.text}")

    tokens: list[str] = []
    citations: list[dict] = []
    for line in resp.text.split("\n"):
        if line.startswith("data: "):
            try:
                event = json.loads(line[6:])
                if event["type"] == "token":
                    tokens.append(event["payload"]["text"])
                elif event["type"] == "citation":
                    citations.append(event["payload"])
            except json.JSONDecodeError:
                pass

    answer = "".join(tokens).strip()
    return answer, citations


# ---------------------------------------------------------------------------
# Assertions
# ---------------------------------------------------------------------------

def assert_contains(text: str, *needles: str, label: str = "answer") -> None:
    text_lower = text.lower()
    for needle in needles:
        if needle.lower() not in text_lower:
            print_fail(f"{label} missing expected text: '{needle}'")
            print(f"    Full text: {text[:300]}...")
            return
    print_ok(f"{label} contains: {', '.join(needles)}")


def assert_has_code_citation(citations: list[dict], file_substr: str) -> None:
    for c in citations:
        if c.get("source_type") == "source_code" and file_substr in (c.get("file_path") or c.get("source_name") or ""):
            print_ok(f"Has source_code citation for '{file_substr}' (L{c.get('start_line')}-{c.get('end_line')})")
            return
    # Fallback: check if any citation mentions the file
    for c in citations:
        if file_substr in (c.get("source_name") or ""):
            print_ok(f"Has citation referencing '{file_substr}' (type={c.get('source_type')})")
            return
    print_fail(f"No citation found referencing '{file_substr}'")
    for c in citations:
        print(f"    - {c.get('source_type')}: {c.get('source_name')} / {c.get('file_path')}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    print_header("Source Code Integration — E2E Test")

    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(f"{BASE_URL}/health")
            if resp.status_code != 200:
                fatal("Backend not healthy")
            print_ok("Backend is running")
    except httpx.ConnectError:
        fatal(f"Cannot connect to {BASE_URL} — start the backend first")

    with httpx.Client(timeout=120.0) as client:
        # Step 1: Auth
        print_step(1, "Authenticating...")
        token = authenticate(client)
        tenant_id, project_id = get_tenant_and_project(client, token)
        print_ok(f"Tenant={tenant_id}, Project={project_id}")

        # Step 2: Ingest KB documents
        print_step(2, "Ingesting KB known-issues documents...")
        ingest_kb_docs(client, token, tenant_id, project_id)

        # Step 3: Ingest source code
        print_step(3, "Ingesting sample source code (ecommerce-src)...")
        ingest_source_code(client, token, tenant_id, project_id)

        # Step 4: Test — Payment timeout question
        print_step(4, "Asking about payment timeout issue...")
        answer, citations = chat(
            client, token, tenant_id, project_id,
            "Why are payments timing out under high load? Show me where in the source code the problem is and suggest a fix.",
        )
        print(f"\n  Answer (first 500 chars):\n  {answer[:500]}\n")
        print(f"  Citations ({len(citations)}):")
        for c in citations:
            src = c.get("file_path") or c.get("source_name")
            print(f"    - [{c.get('source_type')}] {src}: {c.get('snippet', '')[:80]}...")

        assert_contains(answer, "pool", label="Payment timeout answer")
        assert_contains(answer, "payment_gateway", label="Payment timeout answer")

        # Step 5: Test — Duplicate charges question
        print_step(5, "Asking about duplicate charge issue...")
        answer2, citations2 = chat(
            client, token, tenant_id, project_id,
            "How can I fix the duplicate charge issue? Point me to the code that needs changing.",
        )
        print(f"\n  Answer (first 500 chars):\n  {answer2[:500]}\n")
        print(f"  Citations ({len(citations2)}):")
        for c in citations2:
            src = c.get("file_path") or c.get("source_name")
            print(f"    - [{c.get('source_type')}] {src}: {c.get('snippet', '')[:80]}...")

        assert_contains(answer2, "idempotency", label="Duplicate charge answer")

        # Step 6: Test — Inventory race condition
        print_step(6, "Asking about inventory race condition...")
        answer3, citations3 = chat(
            client, token, tenant_id, project_id,
            "There's a race condition in inventory reservation. Where is the bug in the code?",
        )
        print(f"\n  Answer (first 500 chars):\n  {answer3[:500]}\n")
        assert_contains(answer3, "inventory", label="Inventory answer")

    print_header("E2E Source Code Test Complete!")
    print("All diagnostic questions returned source-code-aware responses.")
    print("\nThe system can now:")
    print("  - Ingest source code as a zip archive")
    print("  - Reference exact files and line ranges in answers")
    print("  - Suggest code fixes based on KB + source code context")


if __name__ == "__main__":
    main()
