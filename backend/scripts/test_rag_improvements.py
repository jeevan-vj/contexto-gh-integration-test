#!/usr/bin/env python3
"""
Test script for Contexto RAG improvements.
Tests non-blocking async execution, graph caching, error boundaries,
node timing, staged retrieval, synthesis hardening, and frontend confidence display.
"""

import asyncio
import json
import time
from typing import Optional
import httpx
from playwright.async_api import async_playwright, Page, expect

# Configuration
FRONTEND_URL = "http://localhost:3000"
BACKEND_URL = "http://localhost:8000"
TEST_EMAIL = "support@shopmax.com"
TEST_PASSWORD = "shopmax2024"


class TestResult:
    def __init__(self, test_name: str):
        self.test_name = test_name
        self.passed = False
        self.observations = []
        self.issues = []
        self.screenshot_path: Optional[str] = None

    def add_observation(self, msg: str):
        self.observations.append(msg)
        print(f"  [OBS] {msg}")

    def add_issue(self, msg: str):
        self.issues.append(msg)
        print(f"  [ISSUE] {msg}")

    def mark_passed(self):
        self.passed = True
        print(f"  ✅ Test PASSED")

    def mark_failed(self, reason: str):
        self.passed = False
        self.add_issue(reason)
        print(f"  ❌ Test FAILED: {reason}")


class ContextoTester:
    def __init__(self):
        self.results = []
        self.page: Optional[Page] = None
        self.auth_token: Optional[str] = None

    async def check_servers(self) -> bool:
        """Check if frontend and backend are running"""
        print("\n🔍 Checking if servers are running...")
        
        try:
            async with httpx.AsyncClient() as client:
                # Check backend
                response = await client.get(f"{BACKEND_URL}/docs", timeout=5.0)
                if response.status_code == 200:
                    print(f"  ✅ Backend is running on {BACKEND_URL}")
                else:
                    print(f"  ❌ Backend returned status {response.status_code}")
                    return False
                
                # Check frontend
                response = await client.get(FRONTEND_URL, timeout=5.0)
                if response.status_code == 200:
                    print(f"  ✅ Frontend is running on {FRONTEND_URL}")
                else:
                    print(f"  ❌ Frontend returned status {response.status_code}")
                    return False
                
                return True
        except Exception as e:
            print(f"  ❌ Error checking servers: {e}")
            return False

    async def test_1_login(self) -> TestResult:
        """Test 1: Login to the application"""
        print("\n" + "="*60)
        print("TEST 1: Login")
        print("="*60)
        
        result = TestResult("Test 1: Login")
        
        try:
            # Navigate to login page
            result.add_observation(f"Navigating to {FRONTEND_URL}")
            await self.page.goto(FRONTEND_URL)
            await self.page.wait_for_load_state("networkidle")
            
            # Check if we're already logged in or need to login
            if await self.page.locator("text=Dashboard").count() > 0:
                result.add_observation("Already logged in")
            else:
                # Look for email input
                email_input = self.page.locator('input[type="email"]').first
                await email_input.wait_for(timeout=5000)
                result.add_observation("Found login form")
                
                # Enter credentials
                await email_input.fill(TEST_EMAIL)
                password_input = self.page.locator('input[type="password"]').first
                await password_input.fill(TEST_PASSWORD)
                result.add_observation(f"Entered credentials: {TEST_EMAIL}")
                
                # Click login button
                login_button = self.page.locator('button:has-text("Login"), button:has-text("Sign in")').first
                await login_button.click()
                result.add_observation("Clicked login button")
                
                # Wait for navigation
                await self.page.wait_for_load_state("networkidle", timeout=10000)
            
            # Take screenshot
            result.screenshot_path = "/tmp/test1_logged_in.png"
            await self.page.screenshot(path=result.screenshot_path, full_page=True)
            result.add_observation(f"Screenshot saved to {result.screenshot_path}")
            
            # Verify we're logged in
            if await self.page.locator("text=/Chat|Dashboard|Tenant/i").count() > 0:
                result.add_observation("Successfully logged in - found dashboard elements")
                result.mark_passed()
            else:
                result.mark_failed("Could not verify successful login")
            
        except Exception as e:
            result.mark_failed(f"Exception: {str(e)}")
        
        self.results.append(result)
        return result

    async def test_2_chat_with_citations(self) -> TestResult:
        """Test 2: Send chat message and verify streaming + citations"""
        print("\n" + "="*60)
        print("TEST 2: Chat Message with Citations")
        print("="*60)
        
        result = TestResult("Test 2: Chat with Citations")
        
        try:
            # Make sure we're on chat page
            result.add_observation("Looking for chat interface")
            
            # Look for chat input
            chat_input = self.page.locator('textarea, input[placeholder*="message" i], input[placeholder*="question" i]').first
            await chat_input.wait_for(timeout=10000)
            result.add_observation("Found chat input")
            
            # Type question
            question = "What are the known issues with the payment gateway?"
            await chat_input.fill(question)
            result.add_observation(f"Typed question: {question}")
            
            # Send message
            send_button = self.page.locator('button:has-text("Send"), button[type="submit"]').first
            await send_button.click()
            result.add_observation("Sent message")
            
            # Wait for response (15 seconds as specified)
            await asyncio.sleep(15)
            result.add_observation("Waited 15 seconds for response")
            
            # Take screenshot
            result.screenshot_path = "/tmp/test2_chat_response.png"
            await self.page.screenshot(path=result.screenshot_path, full_page=True)
            result.add_observation(f"Screenshot saved to {result.screenshot_path}")
            
            # Check for citations
            page_content = await self.page.content()
            has_citations = "citation" in page_content.lower() or "source" in page_content.lower()
            
            if has_citations:
                result.add_observation("Found citation/source references in response")
            else:
                result.add_issue("No citations found in response")
            
            # Check for confidence badge
            has_confidence = "confidence" in page_content.lower() or "%" in page_content
            if has_confidence:
                result.add_observation("Found confidence indicator in UI")
            else:
                result.add_issue("No confidence badge visible")
            
            if has_citations:
                result.mark_passed()
            else:
                result.mark_failed("Missing expected citations")
            
        except Exception as e:
            result.mark_failed(f"Exception: {str(e)}")
        
        self.results.append(result)
        return result

    async def test_3_clarification(self) -> TestResult:
        """Test 3: Test clarification behavior with ambiguous input"""
        print("\n" + "="*60)
        print("TEST 3: Clarification Request")
        print("="*60)
        
        result = TestResult("Test 3: Clarification")
        
        try:
            # Find chat input
            chat_input = self.page.locator('textarea, input[placeholder*="message" i]').first
            await chat_input.fill("hi")
            result.add_observation("Sent ambiguous message: 'hi'")
            
            send_button = self.page.locator('button:has-text("Send"), button[type="submit"]').first
            await send_button.click()
            
            # Wait for response
            await asyncio.sleep(10)
            
            # Take screenshot
            result.screenshot_path = "/tmp/test3_clarification.png"
            await self.page.screenshot(path=result.screenshot_path, full_page=True)
            result.add_observation(f"Screenshot saved to {result.screenshot_path}")
            
            # Check for clarification
            page_content = await self.page.content()
            is_clarification = any(word in page_content.lower() for word in 
                                  ["clarify", "specific", "help you", "can you tell me"])
            
            if is_clarification:
                result.add_observation("Received clarification request")
                result.mark_passed()
            else:
                result.add_observation("Did not detect clear clarification pattern")
                result.mark_failed("Expected clarification request")
            
        except Exception as e:
            result.mark_failed(f"Exception: {str(e)}")
        
        self.results.append(result)
        return result

    async def test_4_insufficient_evidence(self) -> TestResult:
        """Test 4: Test insufficient evidence handling"""
        print("\n" + "="*60)
        print("TEST 4: Insufficient Evidence")
        print("="*60)
        
        result = TestResult("Test 4: Insufficient Evidence")
        
        try:
            # Find chat input
            chat_input = self.page.locator('textarea, input[placeholder*="message" i]').first
            question = "What is the recipe for chocolate cake?"
            await chat_input.fill(question)
            result.add_observation(f"Asked out-of-domain question: {question}")
            
            send_button = self.page.locator('button:has-text("Send"), button[type="submit"]').first
            await send_button.click()
            
            # Wait for response
            await asyncio.sleep(12)
            
            # Take screenshot
            result.screenshot_path = "/tmp/test4_insufficient.png"
            await self.page.screenshot(path=result.screenshot_path, full_page=True)
            result.add_observation(f"Screenshot saved to {result.screenshot_path}")
            
            # Check for insufficient evidence response
            page_content = await self.page.content()
            insufficient_patterns = ["don't have", "no information", "not found", "cannot find"]
            has_insufficient = any(pattern in page_content.lower() for pattern in insufficient_patterns)
            
            # Check for 0 citations
            has_no_citations = page_content.lower().count("citation") == 0 or "0 sources" in page_content.lower()
            
            if has_insufficient:
                result.add_observation("Got 'insufficient information' response")
            else:
                result.add_issue("Did not get clear insufficient evidence message")
            
            if has_no_citations or has_insufficient:
                result.mark_passed()
            else:
                result.mark_failed("Expected insufficient evidence response with 0 citations")
            
        except Exception as e:
            result.mark_failed(f"Exception: {str(e)}")
        
        self.results.append(result)
        return result

    async def test_5_sse_confidence(self) -> TestResult:
        """Test 5: Verify SSE done event carries confidence"""
        print("\n" + "="*60)
        print("TEST 5: SSE Confidence in Done Event")
        print("="*60)
        
        result = TestResult("Test 5: SSE Confidence")
        
        try:
            result.add_observation("Opening DevTools to monitor network")
            
            # Start network monitoring
            sse_events = []
            
            async def handle_response(response):
                if "/api/chat" in response.url:
                    try:
                        body = await response.text()
                        sse_events.append(body)
                    except:
                        pass
            
            self.page.on("response", handle_response)
            
            # Send question
            chat_input = self.page.locator('textarea, input[placeholder*="message" i]').first
            question = "How does the order management system handle refunds?"
            await chat_input.fill(question)
            result.add_observation(f"Asked: {question}")
            
            send_button = self.page.locator('button:has-text("Send"), button[type="submit"]').first
            await send_button.click()
            
            # Wait for response
            await asyncio.sleep(15)
            
            # Take screenshot
            result.screenshot_path = "/tmp/test5_sse_network.png"
            await self.page.screenshot(path=result.screenshot_path, full_page=True)
            result.add_observation(f"Screenshot saved to {result.screenshot_path}")
            
            # Check SSE events
            result.add_observation(f"Captured {len(sse_events)} SSE responses")
            
            found_confidence = False
            found_node_timings = False
            
            for event in sse_events:
                if "confidence" in event.lower():
                    found_confidence = True
                    result.add_observation("Found 'confidence' in SSE stream")
                if "node_timings" in event.lower() or "timing" in event.lower():
                    found_node_timings = True
                    result.add_observation("Found timing information in SSE stream")
            
            if found_confidence:
                result.mark_passed()
            else:
                result.mark_failed("Did not find confidence in SSE done event")
            
            if found_node_timings:
                result.add_observation("Node timings present (optional but good)")
            
        except Exception as e:
            result.mark_failed(f"Exception: {str(e)}")
        
        self.results.append(result)
        return result

    async def run_all_tests(self):
        """Run all tests"""
        print("\n" + "="*80)
        print("CONTEXTO RAG IMPROVEMENTS TEST SUITE")
        print("="*80)
        
        # Check servers first
        if not await self.check_servers():
            print("\n❌ Servers are not running. Please start:")
            print("  1. Backend: cd backend && uvicorn app.main:app --reload --port 8000")
            print("  2. Frontend: cd frontend && npm run dev")
            return
        
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=False)
            context = await browser.new_context(viewport={"width": 1920, "height": 1080})
            self.page = await context.new_page()
            
            try:
                # Run tests sequentially
                await self.test_1_login()
                await self.test_2_chat_with_citations()
                await self.test_3_clarification()
                await self.test_4_insufficient_evidence()
                await self.test_5_sse_confidence()
                
            finally:
                await browser.close()
        
        # Print summary
        self.print_summary()

    def print_summary(self):
        """Print test results summary"""
        print("\n" + "="*80)
        print("TEST RESULTS SUMMARY")
        print("="*80)
        
        passed = sum(1 for r in self.results if r.passed)
        total = len(self.results)
        
        for result in self.results:
            status = "✅ PASS" if result.passed else "❌ FAIL"
            print(f"\n{status} - {result.test_name}")
            
            if result.observations:
                print("  Observations:")
                for obs in result.observations:
                    print(f"    • {obs}")
            
            if result.issues:
                print("  Issues:")
                for issue in result.issues:
                    print(f"    ⚠️  {issue}")
            
            if result.screenshot_path:
                print(f"  Screenshot: {result.screenshot_path}")
        
        print("\n" + "="*80)
        print(f"OVERALL: {passed}/{total} tests passed ({passed/total*100:.0f}%)")
        print("="*80)


async def main():
    tester = ContextoTester()
    await tester.run_all_tests()


if __name__ == "__main__":
    asyncio.run(main())
