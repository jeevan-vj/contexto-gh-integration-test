#!/usr/bin/env python3
"""
End-to-end test script for Knowledge Graph pipeline.

This script:
1. Registers a user and creates a tenant
2. Creates a project
3. Ingests the KG test document (kg_test_doc.md)
4. Triggers KG extraction via API
5. Tests chat with an entity-centric question
6. Asserts response contains expected content or citations

Prerequisites:
- Backend running on localhost:8000
- Qdrant and PostgreSQL running (docker compose up -d)
- RAG_KG_ENABLED=true in backend .env
- KG_TEST_ENDPOINT_ENABLED=true in backend .env (for trigger endpoint)
- LLM configured (OpenAI or Ollama) for entity extraction

Usage:
    cd backend
    KG_TEST_ENDPOINT_ENABLED=true RAG_KG_ENABLED=true python scripts/e2e_test_kg.py
"""

import json
import sys
from pathlib import Path

import httpx

BASE_URL = "http://localhost:8000"
KG_TEST_DOC = Path(__file__).parent.parent.parent / "data" / "sample_docs" / "kg_test_doc.md"


def print_header(text: str) -> None:
    print(f"\n{'='*60}")
    print(f"  {text}")
    print(f"{'='*60}\n")


def print_step(step: int, text: str) -> None:
    print(f"[Step {step}] {text}")


def print_success(text: str) -> None:
    print(f"  ✓ {text}")


def print_error(text: str) -> None:
    print(f"  ✗ {text}")


def register_user(client: httpx.Client) -> dict:
    """Register or login user."""
    print_step(1, "Registering user and tenant...")
    response = client.post(
        f"{BASE_URL}/api/auth/register",
        json={"email": "kg-test@acme.com", "password": "securepass123", "tenant_name": "KG Test Tenant"},
    )
    if response.status_code == 409:
        response = client.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "kg-test@acme.com", "password": "securepass123"},
        )
    if response.status_code != 200:
        print_error(f"Auth failed: {response.status_code} - {response.text}")
        sys.exit(1)
    print_success("Authenticated")
    return response.json()


def get_user_info(client: httpx.Client, token: str) -> dict:
    response = client.get(f"{BASE_URL}/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    if response.status_code != 200:
        print_error(f"Failed to get user info: {response.text}")
        sys.exit(1)
    return response.json()


def create_project(client: httpx.Client, token: str, tenant_id: int) -> dict:
    """Create or get project."""
    print_step(2, "Creating project...")
    response = client.get(
        f"{BASE_URL}/api/tenants/{tenant_id}/projects",
        headers={"Authorization": f"Bearer {token}"},
    )
    projects = response.json()
    if projects:
        print_success(f"Using existing project: {projects[0]['name']}")
        return projects[0]
    response = client.post(
        f"{BASE_URL}/api/tenants/{tenant_id}/projects",
        json={"name": "KG Test Project"},
        headers={"Authorization": f"Bearer {token}"},
    )
    if response.status_code != 201:
        print_error(f"Failed to create project: {response.text}")
        sys.exit(1)
    project = response.json()
    print_success(f"Created project: {project['name']}")
    return project


def ingest_kg_doc(client: httpx.Client, token: str, tenant_id: int, project_id: int) -> tuple[str, str]:
    """Ingest kg_test_doc.md. Returns (source_name, source_type)."""
    print_step(3, "Ingesting KG test document...")
    if not KG_TEST_DOC.exists():
        print_error(f"KG test doc not found: {KG_TEST_DOC}")
        sys.exit(1)
    with open(KG_TEST_DOC, "rb") as f:
        response = client.post(
            f"{BASE_URL}/api/ingest/documents",
            data={"tenant_id": str(tenant_id), "project_id": str(project_id)},
            files={"file": (KG_TEST_DOC.name, f, "text/markdown")},
            headers={"Authorization": f"Bearer {token}"},
        )
    if response.status_code != 200:
        print_error(f"Ingest failed: {response.status_code} - {response.text}")
        sys.exit(1)
    result = response.json()
    print_success(f"Ingested {result['source_name']} - Status: {result['status']}")
    return result["source_name"], result["source_type"]


def trigger_kg_extraction(
    client: httpx.Client,
    token: str,
    tenant_id: int,
    project_id: int,
    source_name: str,
    source_type: str,
) -> dict:
    """Trigger KG extraction via API."""
    print_step(4, "Triggering KG extraction...")
    response = client.post(
        f"{BASE_URL}/api/ingest/trigger-kg-extraction",
        json={
            "tenant_id": tenant_id,
            "project_id": project_id,
            "source_name": source_name,
            "source_type": source_type,
        },
        headers={"Authorization": f"Bearer {token}"},
        timeout=180.0,
    )
    if response.status_code == 404:
        print_error("Trigger endpoint not enabled. Set KG_TEST_ENDPOINT_ENABLED=true in .env")
        sys.exit(1)
    if response.status_code != 200:
        print_error(f"KG extraction failed: {response.status_code} - {response.text}")
        sys.exit(1)
    result = response.json()
    print_success(
        f"KG extraction: {result['status']} - "
        f"{result.get('entities_created', 0)} entities, {result.get('relations_created', 0)} relations"
    )
    return result


def chat(client: httpx.Client, token: str, tenant_id: int, project_id: int, question: str) -> tuple[str, list]:
    """Send chat and return (answer, citations)."""
    response = client.post(
        f"{BASE_URL}/api/chat",
        json={"message": question, "tenant_id": tenant_id, "project_id": project_id},
        headers={"Authorization": f"Bearer {token}"},
    )
    if response.status_code != 200:
        return "", []
    full_answer = []
    citations = []
    for line in response.text.split("\n"):
        if line.startswith("data: "):
            try:
                event = json.loads(line[6:])
                if event["type"] == "token":
                    full_answer.append(event["payload"]["text"])
                elif event["type"] == "citation":
                    citations.append(event["payload"])
            except json.JSONDecodeError:
                pass
    return "".join(full_answer).strip(), citations


def run_kg_chat_test(
    client: httpx.Client, token: str, tenant_id: int, project_id: int
) -> bool:
    """Run chat with entity-centric question and verify response."""
    print_step(5, "Testing chat with entity-centric question...")
    question = "How does the Payment Gateway handle refunds?"
    print(f"\n  Q: {question}")
    answer, citations = chat(client, token, tenant_id, project_id, question)
    print(f"  A: {answer[:400]}{'...' if len(answer) > 400 else ''}")
    if citations:
        print(f"\n  Citations: {len(citations)}")
        for c in citations[:3]:
            print(f"    - {c.get('source_name', '?')}: {c.get('snippet', '')[:80]}...")

    has_content = bool(answer and len(answer) > 20)
    has_payment_gateway = "payment" in answer.lower() or "gateway" in answer.lower() or "refund" in answer.lower()
    passed = has_content and (has_payment_gateway or len(citations) > 0)
    if passed:
        print_success("KG E2E test passed: response contains relevant content")
    else:
        print_error("KG E2E test failed: expected answer about Payment Gateway/refunds")
    return passed


def main() -> None:
    print_header("Knowledge Graph End-to-End Test")

    try:
        with httpx.Client(timeout=30.0) as c:
            r = c.get(f"{BASE_URL}/health")
            if r.status_code != 200:
                print_error("Backend not healthy")
                sys.exit(1)
        print_success("Backend server is running")
    except httpx.ConnectError:
        print_error(f"Cannot connect to {BASE_URL}")
        print("\nPrerequisites:")
        print("  1. docker compose up -d qdrant postgres")
        print("  2. cd backend && uvicorn app.main:app --reload")
        print("  3. RAG_KG_ENABLED=true KG_TEST_ENDPOINT_ENABLED=true in .env")
        sys.exit(1)

    with httpx.Client(timeout=90.0) as client:
        auth = register_user(client)
        token = auth["access_token"]
        user_info = get_user_info(client, token)
        tenant_id = user_info["tenants"][0]["id"]
        project = create_project(client, token, tenant_id)
        project_id = project["id"]

        source_name, source_type = ingest_kg_doc(client, token, tenant_id, project_id)
        kg_result = trigger_kg_extraction(
            client, token, tenant_id, project_id, source_name, source_type
        )
        if kg_result["status"] == "skipped":
            print_error("KG extraction skipped (no chunks). Ensure ingestion completed.")
            sys.exit(1)

        passed = run_kg_chat_test(client, token, tenant_id, project_id)

    print_header("Test Complete!" if passed else "Test Failed")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
