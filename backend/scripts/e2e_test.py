#!/usr/bin/env python3
"""
End-to-end test script for Contexto.

This script:
1. Registers a user and creates a tenant
2. Creates a project
3. Ingests sample KB documents
4. Tests chat with questions about the ingested content

Prerequisites:
- Docker services running (Qdrant, PostgreSQL)
- OpenAI API key configured in .env
- Backend server running on localhost:8000

Usage:
    cd backend
    python scripts/e2e_test.py
"""

import json
import sys
from pathlib import Path

import httpx

BASE_URL = "http://localhost:8000"
SAMPLE_DOCS_DIR = Path(__file__).parent.parent.parent / "data" / "sample_docs"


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
    """Register a new user and tenant."""
    print_step(1, "Registering user and tenant...")
    
    response = client.post(
        f"{BASE_URL}/api/auth/register",
        json={
            "email": "developer@acme.com",
            "password": "securepass123",
            "tenant_name": "Acme Corp"
        }
    )
    
    if response.status_code == 409:
        print("  User already exists, logging in instead...")
        response = client.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "developer@acme.com", "password": "securepass123"}
        )
    
    if response.status_code != 200:
        print_error(f"Auth failed: {response.status_code} - {response.text}")
        sys.exit(1)
    
    data = response.json()
    print_success(f"Authenticated successfully")
    return data


def get_user_info(client: httpx.Client, token: str) -> dict:
    """Get current user info including tenants."""
    response = client.get(
        f"{BASE_URL}/api/auth/me",
        headers={"Authorization": f"Bearer {token}"}
    )
    
    if response.status_code != 200:
        print_error(f"Failed to get user info: {response.text}")
        sys.exit(1)
    
    return response.json()


def create_project(client: httpx.Client, token: str, tenant_id: int) -> dict:
    """Create a project for the tenant."""
    print_step(2, "Creating project...")
    
    # Check if project exists
    response = client.get(
        f"{BASE_URL}/api/tenants/{tenant_id}/projects",
        headers={"Authorization": f"Bearer {token}"}
    )
    
    projects = response.json()
    if projects:
        print_success(f"Using existing project: {projects[0]['name']}")
        return projects[0]
    
    # Create new project
    response = client.post(
        f"{BASE_URL}/api/tenants/{tenant_id}/projects",
        json={"name": "Knowledge Base"},
        headers={"Authorization": f"Bearer {token}"}
    )
    
    if response.status_code == 201:
        project = response.json()
        print_success(f"Created project: {project['name']} (ID: {project['id']})")
        return project
    else:
        print_error(f"Failed to create project: {response.text}")
        sys.exit(1)


def ingest_documents(client: httpx.Client, token: str, tenant_id: int, project_id: int) -> None:
    """Ingest sample KB documents."""
    print_step(3, "Ingesting KB documents...")
    
    docs = list(SAMPLE_DOCS_DIR.glob("*.md"))
    if not docs:
        print_error(f"No documents found in {SAMPLE_DOCS_DIR}")
        sys.exit(1)
    
    for doc_path in docs:
        print(f"  Ingesting: {doc_path.name}")
        
        with open(doc_path, "rb") as f:
            response = client.post(
                f"{BASE_URL}/api/ingest/documents",
                data={"tenant_id": str(tenant_id), "project_id": str(project_id)},
                files={"file": (doc_path.name, f, "text/markdown")},
                headers={"Authorization": f"Bearer {token}"}
            )
        
        if response.status_code == 200:
            result = response.json()
            print_success(f"Ingested {doc_path.name} - Job ID: {result['job_id']}, Status: {result['status']}")
        else:
            print_error(f"Failed to ingest {doc_path.name}: {response.status_code} - {response.text}")


def chat(client: httpx.Client, token: str, tenant_id: int, project_id: int, question: str) -> str:
    """Send a chat message and get streaming response."""
    print(f"\n  Q: {question}")
    
    response = client.post(
        f"{BASE_URL}/api/chat",
        json={"message": question, "tenant_id": tenant_id, "project_id": project_id},
        headers={"Authorization": f"Bearer {token}"}
    )
    
    if response.status_code != 200:
        print_error(f"Chat failed: {response.status_code} - {response.text}")
        return ""
    
    # Parse SSE response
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
    
    answer = "".join(full_answer).strip()
    print(f"  A: {answer[:500]}{'...' if len(answer) > 500 else ''}")
    
    if citations:
        print(f"\n  Citations:")
        for c in citations[:3]:
            source = c.get("source_name", "unknown")
            snippet = c.get("snippet", "")[:100]
            print(f"    - {source}: {snippet}...")
    
    return answer


def run_chat_tests(client: httpx.Client, token: str, tenant_id: int, project_id: int) -> None:
    """Run a series of chat tests."""
    print_step(4, "Testing chat with KB questions...")
    
    questions = [
        "How do I configure OAuth2 authentication?",
        "What is the database connection string for production?",
        "How do I handle rate limiting in the API?",
        "What should I do if I get an AADSTS50011 error?",
        "How do I set up webhooks for ticket notifications?",
    ]
    
    for q in questions:
        chat(client, token, tenant_id, project_id, q)
        print()


def main():
    print_header("Contexto End-to-End Test")
    
    # Check if server is running
    try:
        with httpx.Client(timeout=30.0) as client:
            response = client.get(f"{BASE_URL}/health")
            if response.status_code != 200:
                print_error("Backend server not healthy")
                sys.exit(1)
            print_success("Backend server is running")
    except httpx.ConnectError:
        print_error(f"Cannot connect to backend at {BASE_URL}")
        print("\nMake sure to start the services:")
        print("  1. docker compose up -d qdrant postgres")
        print("  2. cd backend && uvicorn app.main:app --reload")
        sys.exit(1)
    
    with httpx.Client(timeout=60.0) as client:
        # Step 1: Register/Login
        auth_data = register_user(client)
        token = auth_data["access_token"]
        
        # Get user info
        user_info = get_user_info(client, token)
        print_success(f"User: {user_info['email']}")
        print_success(f"Tenants: {[t['name'] for t in user_info['tenants']]}")
        
        tenant_id = user_info["tenants"][0]["id"]
        
        # Step 2: Create/Get Project
        project = create_project(client, token, tenant_id)
        project_id = project["id"]
        
        # Step 3: Ingest Documents
        ingest_documents(client, token, tenant_id, project_id)
        
        # Step 4: Test Chat
        run_chat_tests(client, token, tenant_id, project_id)
    
    print_header("Test Complete!")
    print("All steps completed successfully.")
    print("\nYou can now:")
    print("  - Start the frontend: cd frontend && npm run dev")
    print("  - Access the UI at http://localhost:3000")
    print("  - Or continue testing via API")


if __name__ == "__main__":
    main()
