# Contexto RAG Improvements Test Report

## Test Environment
- **Frontend URL**: http://localhost:3000
- **Backend URL**: http://localhost:8000
- **Test Credentials**: support@shopmax.com / shopmax2024
- **Date**: March 9, 2026

## Prerequisites
Before running tests, ensure both servers are running:

1. **Backend** (Terminal 1):
   ```bash
   cd backend
   source .venv/bin/activate
   uvicorn app.main:app --reload --port 8000
   ```

2. **Frontend** (Terminal 2):
   ```bash
   cd frontend
   npm run dev
   ```

3. **Services** (Terminal 3):
   ```bash
   docker-compose up -d  # Qdrant + PostgreSQL
   ```

## Automated API Tests

Run the automated backend API test:

```bash
cd backend
./scripts/test_api.sh
```

This will test:
- ✅ Login authentication
- ✅ Chat API with SSE streaming
- ✅ Confidence values in SSE done events
- ✅ Node timing information
- ✅ Citations in responses
- ✅ Clarification behavior
- ✅ Insufficient evidence handling

## Manual UI Tests

### Test 1: Login ✓

**Steps:**
1. Navigate to http://localhost:3000
2. If login page appears, enter:
   - Email: `support@shopmax.com`
   - Password: `shopmax2024`
3. Click "Login" or "Sign in"
4. Take screenshot of logged-in state

**Expected Results:**
- ✅ Successful login
- ✅ Dashboard or chat interface visible
- ✅ Tenant/project selector visible (if applicable)

**Screenshot Location:** `/tmp/test1_logged_in.png`

**Observations:**
- [ ] Login successful
- [ ] Session persists across page reloads
- [ ] User context displayed (email/tenant)

**Issues Found:** _None expected_

---

### Test 2: Chat Message with Citations & Confidence Badge ⭐

**Steps:**
1. Ensure a tenant/project is selected in the context selector
2. In chat input, type: `What are the known issues with the payment gateway?`
3. Press Send or Enter
4. Wait at least 15 seconds for complete response
5. Take screenshot showing full response with citations

**Expected Results:**
- ✅ Message streams progressively (not all at once)
- ✅ Response includes relevant content about payment gateway
- ✅ Citation cards appear below the answer
- ✅ Each citation shows:
  - Source name (e.g., "payment-gateway-known-issues.md")
  - Excerpt/snippet from source
  - Link to view full document
- ✅ **NEW: Confidence badge appears near "Sources" label**
  - Green badge (70-100%): High confidence
  - Yellow badge (40-69%): Medium confidence  
  - Red badge (<40%): Low confidence
  - Example: "85% confidence" in green

**Screenshot Location:** `/tmp/test2_chat_response.png`

**Observations:**
- [ ] Streaming works smoothly
- [ ] Response is relevant and accurate
- [ ] Citations match answer content
- [ ] Citation links work (can view source documents)
- [ ] **Confidence badge visible with percentage**
- [ ] **Badge color matches confidence level**

**Issues to Check:**
- Does the response arrive in chunks (streaming)?
- Are citations clickable?
- Is the confidence percentage reasonable (50-90% typical)?
- Does the badge color make sense?

---

### Test 3: Clarification Behavior ✓

**Steps:**
1. Clear chat or start new conversation
2. Type a very short ambiguous message: `hi`
3. Send the message
4. Wait for response (should be quick, <5 seconds)
5. Take screenshot

**Expected Results:**
- ✅ System recognizes ambiguous input
- ✅ Response asks for clarification, such as:
  - "How can I help you today?"
  - "What would you like to know about?"
  - "Can you provide more details?"
- ✅ No citations shown (since no knowledge retrieval occurred)
- ✅ No confidence badge (or shows "N/A")

**Screenshot Location:** `/tmp/test3_clarification.png`

**Observations:**
- [ ] Clarification request received
- [ ] Tone is helpful and professional
- [ ] No hallucinated answers
- [ ] Gatekeeper node correctly identified ambiguity

**Issues to Check:**
- Did it try to answer "hi" instead of asking for clarification?
- Check backend logs for "needs_clarification: true"

---

### Test 4: Insufficient Evidence ✓

**Steps:**
1. Type a question completely outside the knowledge base: `What is the recipe for chocolate cake?`
2. Send the message
3. Wait for response (~10 seconds)
4. Take screenshot

**Expected Results:**
- ✅ System recognizes out-of-domain query
- ✅ Response indicates insufficient knowledge:
  - "I don't have enough information..."
  - "I cannot find relevant information about..."
  - "This topic is not covered in the knowledge base..."
- ✅ **0 citations shown**
- ✅ Confidence badge shows 0% or "Low confidence" (red)

**Screenshot Location:** `/tmp/test4_insufficient.png`

**Observations:**
- [ ] No hallucinated recipe
- [ ] Clear "insufficient evidence" message
- [ ] No citations (expected)
- [ ] Confidence appropriately low or zero

**Issues to Check:**
- Did it make up an answer?
- Did it return irrelevant citations?
- Is the confidence score appropriately low?

---

### Test 5: SSE Done Event with Confidence & Node Timings ⭐

**Steps:**
1. Open Browser DevTools (F12 or Cmd+Option+I)
2. Go to **Network** tab
3. Filter by "Fetch/XHR" or search for `/api/chat`
4. Type question: `How does the order management system handle refunds?`
5. Send the message
6. In Network tab, find the `/api/chat` request
7. Click on it and view the **Response** tab
8. Scroll to the bottom to see the `done` event
9. Take screenshot of the response showing the done event JSON

**Expected Results:**
- ✅ SSE stream contains multiple events:
  - `token` events (streaming text)
  - `citation` events (sources)
  - `done` event (final metadata)
- ✅ **`done` event includes:**
  ```json
  {
    "type": "done",
    "confidence": 0.85,
    "node_timings": {
      "gatekeeper": 0.234,
      "retrieve": 1.456,
      "synthesis": 3.891
    }
  }
  ```
- ✅ Confidence value is between 0.0 and 1.0
- ✅ Node timings show execution time per agent node in seconds

**Screenshot Location:** `/tmp/test5_sse_network.png`

**Observations:**
- [ ] `confidence` field present in done event
- [ ] `node_timings` field present (optional but recommended)
- [ ] Confidence value is reasonable (0.5-0.95 typical)
- [ ] Timings show which nodes took longest

**Issues to Check:**
- Is confidence missing from done event?
- Are timings present (backend should send them)?
- Do timings add up reasonably (total should be <10 seconds for good performance)?

**How to Interpret Timings:**
- **gatekeeper**: Should be <0.5s (fast validation)
- **retrieve**: Should be <2s (vector search + reranking)
- **synthesis**: Should be 2-5s (LLM generation)
- If any node exceeds these, there may be a performance issue

---

## Backend Improvements Checklist

Verify these improvements are working:

### 1. Non-blocking Async Graph Execution ⚡
- [ ] `asyncio.to_thread` is used in `backend/app/api/chat.py`
- [ ] Event loop is not blocked during graph execution
- [ ] Check backend logs for "Running graph in thread pool" or similar

**How to Verify:**
- Backend should remain responsive during chat requests
- Multiple concurrent chat requests should not block each other

### 2. Graph Caching 🚀
- [ ] `get_compiled_graph()` returns singleton instance
- [ ] Graph is compiled once at startup, not per request
- [ ] Check logs for "Graph already compiled" on subsequent requests

**How to Verify:**
- First request may be slower (compiling graph)
- Subsequent requests should be faster (cached graph)

### 3. Error Boundaries 🛡️
- [ ] If any node crashes, a safe error response is returned
- [ ] No 500 errors, instead graceful error messages
- [ ] Check `backend/app/agents/graph.py` for try/except blocks

**How to Test:**
- Simulate error by temporarily breaking a node
- Should get "An error occurred" message, not stack trace

### 4. Node Timing ⏱️
- [ ] Each node records execution time
- [ ] `node_timings` dict in state tracks times
- [ ] Timings sent in SSE done event

**Verification:** See Test 5 above

### 5. Staged Retrieval 🎯
- [ ] Query expansion only happens when initial results are weak
- [ ] Quality gate checks retrieval scores
- [ ] Check `backend/app/agents/retrieval.py` for staged logic

**How to Verify:**
- Good queries with high scores skip expansion (faster)
- Weak queries trigger expansion (better results)
- Check logs for "Query expansion skipped" or "Expanding query"

### 6. Synthesis Hardening 💪
- [ ] Pydantic validation on LLM output
- [ ] Citation claim-check with retry
- [ ] Token budget management
- [ ] Check `backend/app/agents/synthesis.py`

**How to Verify:**
- Responses always have valid structure
- Citations match answer content (no hallucinated sources)
- Responses respect token limits (no cutoffs)

### 7. Confidence in SSE 📊
- [ ] `done` event carries `confidence` field
- [ ] Frontend parses and displays confidence
- [ ] Confidence is calculated from retrieval scores + synthesis quality

**Verification:** See Test 2 & 5 above

### 8. Frontend Confidence Badge 🎨
- [ ] Colored badge near "Sources" label
- [ ] Green (70-100%), Yellow (40-69%), Red (<40%)
- [ ] Badge only shows when citations exist
- [ ] Check `frontend/src/components/chat/chat-interface.tsx`

**Verification:** See Test 2 above

---

## Test Results Summary

| Test | Status | Pass/Fail | Notes |
|------|--------|-----------|-------|
| 1. Login | ⬜ | ⬜ | |
| 2. Chat with Citations & Confidence | ⬜ | ⬜ | |
| 3. Clarification | ⬜ | ⬜ | |
| 4. Insufficient Evidence | ⬜ | ⬜ | |
| 5. SSE Confidence & Timings | ⬜ | ⬜ | |

**Overall Result:** ⬜ PASS / ⬜ FAIL / ⬜ PARTIAL

---

## Issues Found

### Critical Issues 🔴
_List any blocking issues here_

### Minor Issues 🟡
_List any non-blocking issues here_

### Enhancements Suggested 💡
_List any improvement ideas here_

---

## Performance Metrics

From Test 5, record observed timings:

| Node | Time (seconds) | Status |
|------|----------------|--------|
| Gatekeeper | | ⬜ Fast (<0.5s) / ⬜ Slow |
| Retrieve | | ⬜ Fast (<2s) / ⬜ Slow |
| Synthesis | | ⬜ Fast (<5s) / ⬜ Slow |
| **Total** | | |

**Confidence Scores Observed:**
- Test 2 (Payment Gateway): __%
- Test 5 (Order Management): __%

---

## Conclusion

**Summary:** _[Write a brief summary of test results]_

**Key Findings:**
- ✅ _[List what worked well]_
- ⚠️ _[List what needs attention]_
- 🔴 _[List any critical issues]_

**Recommendations:**
1. _[Action item 1]_
2. _[Action item 2]_
3. _[Action item 3]_

---

## Appendix: Code Locations

### Backend
- **Graph execution:** `backend/app/agents/graph.py`
- **Gatekeeper node:** `backend/app/agents/gatekeeper.py`
- **Retrieval node:** `backend/app/agents/retrieval.py`
- **Synthesis node:** `backend/app/agents/synthesis.py`
- **Chat API:** `backend/app/api/chat.py`
- **State management:** `backend/app/agents/state.py`

### Frontend
- **Chat interface:** `frontend/src/components/chat/chat-interface.tsx`
- **Chat stream hook:** `frontend/src/hooks/use-chat-stream.ts`
- **Type definitions:** `frontend/src/types/index.ts`

---

## Quick Command Reference

```bash
# Start backend
cd backend && source .venv/bin/activate && uvicorn app.main:app --reload --port 8000

# Start frontend
cd frontend && npm run dev

# Run API tests
cd backend && ./scripts/test_api.sh

# Check backend logs
tail -f backend/app.log

# Test specific endpoint
curl -X POST http://localhost:8000/api/chat \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"message":"test","tenant_id":1,"project_id":1}'
```
