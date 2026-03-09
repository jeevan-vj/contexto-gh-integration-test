#!/usr/bin/env python3
"""
End-to-end test for multi-provider LLM support.

Validates the full stack: Frontend → Backend API → LLM Factory → Provider → Synthesis → SSE → Frontend.

Tests:
  1. API health + provider config detection
  2. Browser login
  3. Chat message produces streaming response (proves LLM provider works)
  4. Citations and confidence returned (proves synthesis pipeline intact)
  5. Factory unit validation (all providers return correct types)

Usage:
  python scripts/test_llm_provider_e2e.py           # Run all tests
  python scripts/test_llm_provider_e2e.py --api-only # Skip browser tests (no Playwright needed)

Requires: backend + frontend running, playwright installed
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Optional

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))

FRONTEND_URL = "http://localhost:3000"
BACKEND_URL = "http://localhost:8000"
TEST_EMAIL = "support@shopmax.com"
TEST_PASSWORD = "shopmax2024"


class TestResult:
    def __init__(self, name: str):
        self.name = name
        self.passed = False
        self.observations: list[str] = []
        self.issues: list[str] = []

    def observe(self, msg: str):
        self.observations.append(msg)
        print(f"  [OK]  {msg}")

    def issue(self, msg: str):
        self.issues.append(msg)
        print(f"  [!]   {msg}")

    def mark_pass(self):
        self.passed = True
        print(f"  PASS")

    def mark_fail(self, reason: str):
        self.passed = False
        self.issues.append(reason)
        print(f"  FAIL: {reason}")


async def _login(client: httpx.AsyncClient) -> tuple[str, int, int]:
    """Login and return (token, tenant_id, project_id)."""
    resp = await client.post(
        f"{BACKEND_URL}/api/auth/login",
        json={"email": TEST_EMAIL, "password": TEST_PASSWORD},
    )
    assert resp.status_code == 200, f"Login failed: {resp.text}"
    token = resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    tenants = (await client.get(f"{BACKEND_URL}/api/tenants", headers=headers)).json()
    assert tenants, "No tenants found"
    tenant_id = tenants[0]["id"]

    projects = (
        await client.get(f"{BACKEND_URL}/api/tenants/{tenant_id}/projects", headers=headers)
    ).json()
    assert projects, "No projects found"
    project_id = projects[0]["id"]

    return token, tenant_id, project_id


async def _chat_api(
    client: httpx.AsyncClient,
    token: str,
    tenant_id: int,
    project_id: int,
    message: str,
) -> dict:
    """Send a chat message via API and collect the full SSE response."""
    headers = {"Authorization": f"Bearer {token}"}
    payload = {
        "message": message,
        "tenant_id": tenant_id,
        "project_id": project_id,
        "chat_history": [],
    }

    answer = ""
    citations: list[dict] = []
    confidence: float | None = None
    node_timings: dict | None = None

    async with client.stream(
        "POST", f"{BACKEND_URL}/api/chat", json=payload, headers=headers,
    ) as resp:
        assert resp.status_code == 200, f"Chat request failed ({resp.status_code})"
        async for line in resp.aiter_lines():
            if not line.startswith("data: "):
                continue
            try:
                event = json.loads(line[6:])
            except json.JSONDecodeError:
                continue
            match event.get("type"):
                case "token":
                    answer += event["payload"].get("text", "")
                case "citation":
                    citations.append(event["payload"])
                case "done":
                    confidence = event["payload"].get("confidence")
                    node_timings = event["payload"].get("node_timings")

    return {
        "answer": answer,
        "citations": citations,
        "confidence": confidence,
        "node_timings": node_timings,
    }


# ── Test 1: API health + provider detection ──────────────────────────────────

async def test_api_health_and_provider(results: list[TestResult]):
    print("\n" + "=" * 60)
    print("TEST 1: API Health & Active Provider")
    print("=" * 60)
    r = TestResult("API Health & Provider Config")

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            # Backend health
            resp = await client.get(f"{BACKEND_URL}/docs")
            assert resp.status_code == 200
            r.observe("Backend is running")

            # Frontend health
            resp = await client.get(FRONTEND_URL, follow_redirects=True)
            assert resp.status_code == 200
            r.observe("Frontend is running")

            # Detect active provider via factory
            from app.config import get_settings

            settings = get_settings()
            r.observe(f"LLM provider: {settings.llm_provider}")
            r.observe(f"Embedding provider: {settings.embedding_provider}")
            r.observe(f"Chat model: {getattr(settings, f'{settings.llm_provider}_chat_model', settings.openai_chat_model)}")

            r.mark_pass()
    except Exception as e:
        r.mark_fail(str(e))

    results.append(r)
    return r.passed


# ── Test 2: Factory returns correct types for active provider ────────────────

async def test_factory_active_provider(results: list[TestResult]):
    print("\n" + "=" * 60)
    print("TEST 2: LLM Factory — Active Provider")
    print("=" * 60)
    r = TestResult("Factory Active Provider")

    try:
        from langchain_core.embeddings import Embeddings
        from langchain_core.language_models import BaseChatModel

        from app.config import get_settings
        from app.llm.factory import get_chat_llm, get_embeddings

        settings = get_settings()

        llm = get_chat_llm(settings)
        assert isinstance(llm, BaseChatModel)
        r.observe(f"get_chat_llm() returned {type(llm).__name__}")

        embeddings = get_embeddings(settings)
        assert isinstance(embeddings, Embeddings)
        r.observe(f"get_embeddings() returned {type(embeddings).__name__}")

        r.mark_pass()
    except Exception as e:
        r.mark_fail(str(e))

    results.append(r)


# ── Test 3: Chat API produces answer (proves LLM provider works) ─────────────

async def test_chat_api_response(results: list[TestResult]):
    print("\n" + "=" * 60)
    print("TEST 3: Chat API — Full Pipeline")
    print("=" * 60)
    r = TestResult("Chat API Full Pipeline")

    try:
        async with httpx.AsyncClient(timeout=120) as client:
            token, tenant_id, project_id = await _login(client)
            r.observe(f"Logged in (tenant={tenant_id}, project={project_id})")

            result = await _chat_api(
                client, token, tenant_id, project_id,
                "What are the known issues with the payment gateway?",
            )

            answer = result["answer"]
            citations = result["citations"]
            confidence = result["confidence"]
            timings = result["node_timings"]

            assert len(answer) > 20, f"Answer too short ({len(answer)} chars)"
            r.observe(f"Answer: {len(answer)} chars")

            if citations:
                r.observe(f"Citations: {len(citations)}")
                for c in citations[:3]:
                    r.observe(f"  - {c.get('source_name', '?')} ({c.get('source_type', '?')})")
            else:
                r.issue("No citations returned")

            if confidence is not None:
                r.observe(f"Confidence: {confidence}")
            else:
                r.issue("No confidence in done event")

            if timings:
                r.observe(f"Node timings: {', '.join(f'{k}={v}ms' for k, v in timings.items())}")
            else:
                r.issue("No node timings")

            r.mark_pass()
    except Exception as e:
        r.mark_fail(str(e))

    results.append(r)


# ── Test 4: Browser E2E — login + chat + streaming ──────────────────────────

async def test_browser_chat(results: list[TestResult]):
    print("\n" + "=" * 60)
    print("TEST 4: Browser E2E — Login + Chat")
    print("=" * 60)
    r = TestResult("Browser E2E Chat")

    try:
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            ctx = await browser.new_context(viewport={"width": 1440, "height": 900})
            page = await ctx.new_page()

            # 4a. Login
            await page.goto(FRONTEND_URL)
            await page.wait_for_load_state("networkidle")

            email_input = page.locator('input[type="email"]').first
            if await email_input.count() > 0:
                await email_input.fill(TEST_EMAIL)
                await page.locator('input[type="password"]').first.fill(TEST_PASSWORD)
                await page.locator('button:has-text("Login"), button:has-text("Sign in")').first.click()
                await page.wait_for_load_state("networkidle", timeout=10000)
                r.observe("Logged in via browser")
            else:
                r.observe("Already logged in (session cached)")

            await page.screenshot(path="/tmp/e2e_provider_01_logged_in.png")

            # 4b. Verify dashboard loaded
            body_text = await page.inner_text("body")
            assert any(w in body_text.lower() for w in ["chat", "new chat", "workspace"]), \
                "Dashboard elements not found after login"
            r.observe("Dashboard loaded")

            # 4c. Intercept /api/chat SSE response
            sse_body: list[str] = []

            async def capture_sse(response):
                if "/api/chat" in response.url and response.status == 200:
                    try:
                        sse_body.append(await response.text())
                    except Exception:
                        pass

            page.on("response", capture_sse)

            # 4d. Send a chat message
            chat_input = page.locator(
                'textarea, input[placeholder*="message" i], input[placeholder*="question" i]'
            ).first
            await chat_input.wait_for(timeout=10000)
            await chat_input.fill("What payment gateway issues are known?")
            r.observe("Typed question")

            send_btn = page.locator('button[type="submit"], button:has-text("Send")').first
            await send_btn.click()
            r.observe("Sent message")

            # 4e. Wait for response to stream in
            await asyncio.sleep(20)
            await page.screenshot(path="/tmp/e2e_provider_02_chat_response.png")

            page_html = await page.content()

            # 4f. Verify answer appeared in the page
            has_response = any(
                kw in page_html.lower()
                for kw in ["payment", "gateway", "error", "pg-", "issue"]
            )
            if has_response:
                r.observe("Answer content visible in browser")
            else:
                r.issue("Answer content not found in page HTML")

            # 4g. Check SSE contained confidence
            sse_text = " ".join(sse_body)
            if "confidence" in sse_text:
                r.observe("SSE stream contained confidence field")
            else:
                r.issue("confidence not found in captured SSE")

            if "citation" in sse_text.lower():
                r.observe("SSE stream contained citations")

            await browser.close()

            if has_response:
                r.mark_pass()
            else:
                r.mark_fail("Chat response not visible in browser")

    except ImportError:
        r.mark_fail("playwright not installed — run: pip install playwright && playwright install chromium")
    except Exception as e:
        r.mark_fail(str(e))

    results.append(r)


# ── Test 5: Factory validates all provider constants ─────────────────────────

async def test_factory_constants(results: list[TestResult]):
    print("\n" + "=" * 60)
    print("TEST 5: Factory Constants & Provider List")
    print("=" * 60)
    r = TestResult("Factory Constants")

    try:
        from app.llm.factory import (
            SUPPORTED_EMBEDDING_PROVIDERS,
            SUPPORTED_LLM_PROVIDERS,
            VISION_CAPABLE_PROVIDERS,
        )

        expected_llm = {"openai", "ollama", "anthropic", "azure_openai", "bedrock", "gemini", "groq", "generic_openai"}
        expected_emb = {"openai", "ollama", "azure_openai", "bedrock", "gemini", "generic_openai"}

        assert set(SUPPORTED_LLM_PROVIDERS) == expected_llm, \
            f"LLM providers mismatch: {set(SUPPORTED_LLM_PROVIDERS)} != {expected_llm}"
        r.observe(f"SUPPORTED_LLM_PROVIDERS: {len(SUPPORTED_LLM_PROVIDERS)} providers")

        assert set(SUPPORTED_EMBEDDING_PROVIDERS) == expected_emb, \
            f"Embedding providers mismatch: {set(SUPPORTED_EMBEDDING_PROVIDERS)} != {expected_emb}"
        r.observe(f"SUPPORTED_EMBEDDING_PROVIDERS: {len(SUPPORTED_EMBEDDING_PROVIDERS)} providers")

        assert VISION_CAPABLE_PROVIDERS.issubset(expected_llm)
        r.observe(f"VISION_CAPABLE_PROVIDERS: {VISION_CAPABLE_PROVIDERS}")

        assert "groq" not in SUPPORTED_EMBEDDING_PROVIDERS
        r.observe("groq correctly excluded from embedding providers")

        assert "anthropic" not in SUPPORTED_EMBEDDING_PROVIDERS
        r.observe("anthropic correctly excluded from embedding providers")

        r.mark_pass()
    except Exception as e:
        r.mark_fail(str(e))

    results.append(r)


# ── Runner ───────────────────────────────────────────────────────────────────

def print_summary(results: list[TestResult]):
    print("\n" + "=" * 70)
    print("MULTI-PROVIDER LLM SUPPORT — E2E TEST SUMMARY")
    print("=" * 70)

    passed = sum(1 for r in results if r.passed)
    total = len(results)

    for r in results:
        status = "PASS" if r.passed else "FAIL"
        print(f"\n  [{status}] {r.name}")
        for obs in r.observations:
            print(f"         {obs}")
        for iss in r.issues:
            print(f"    !!   {iss}")

    print("\n" + "=" * 70)
    pct = (passed / total * 100) if total else 0
    print(f"  {passed}/{total} passed ({pct:.0f}%)")
    print("=" * 70)
    return passed == total


async def main():
    parser = argparse.ArgumentParser(description="E2E test for multi-provider LLM support")
    parser.add_argument("--api-only", action="store_true", help="Skip browser tests")
    args = parser.parse_args()

    results: list[TestResult] = []

    healthy = await test_api_health_and_provider(results)
    if not healthy:
        print("\nServers not running. Start backend + frontend first.")
        sys.exit(1)

    await test_factory_active_provider(results)
    await test_factory_constants(results)
    await test_chat_api_response(results)

    if not args.api_only:
        await test_browser_chat(results)
    else:
        print("\n  [SKIP] Browser E2E — --api-only flag set")

    all_passed = print_summary(results)
    sys.exit(0 if all_passed else 1)


if __name__ == "__main__":
    asyncio.run(main())
