# Contexto RAG Improvements Testing - Instructions & Test Report

## Current Status: ⚠️ MANUAL TESTING REQUIRED

Due to environment limitations, automated browser testing could not be completed. However, I've created comprehensive test artifacts for manual execution.

---

## 📦 Test Artifacts Created

### 1. **Automated API Test Script** ✅
**Location:** `backend/scripts/test_api.sh`

This bash script tests all backend API functionality without requiring a browser:
- Authentication (login)
- Chat API with SSE streaming
- Confidence values in responses
- Node timing information
- Citations
- Clarification behavior
- Insufficient evidence handling

### 2. **Comprehensive Test Report Template** ✅
**Location:** `TEST_REPORT.md` (project root)

Detailed manual testing guide with:
- Step-by-step test procedures
- Expected results for each test
- Screenshot locations
- Checklist for all 8 improvements
- Performance metrics tracking
- Issues tracking template

### 3. **Python Browser Test Script** ✅
**Location:** `backend/scripts/test_rag_improvements.py`

Playwright-based automated browser test (requires setup):
- All 5 UI tests automated
- Screenshot capture
- Network monitoring
- SSE event inspection

---

## 🚀 How to Run Tests

### Option 1: Automated API Tests (Recommended - No Browser Needed)

```bash
# 1. Start services
cd /Users/jeevan.wijerathna/datacom/Contexto
docker-compose up -d

# 2. Start backend (in Terminal 1)
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload --port 8000

# 3. Run API tests (in Terminal 2)
cd backend
chmod +x scripts/test_api.sh
./scripts/test_api.sh
```

**Expected output:**
```
==========================================
Contexto RAG Improvements Test
==========================================

Checking if backend is running...
✅ Backend is running
✅ Login successful
...
✅ Found 'confidence' in SSE stream
Confidence: 0.85
✅ Found 'node_timings' in SSE stream
✅ Found citations/sources in response
...
```

### Option 2: Manual UI Tests (With Browser)

```bash
# 1-2. Same as above (services + backend)

# 3. Start frontend (in Terminal 3)
cd frontend
npm run dev

# 4. Open browser and follow TEST_REPORT.md
open http://localhost:3000
```

Then follow the detailed test procedures in `TEST_REPORT.md`.

### Option 3: Automated Browser Tests (Requires Setup)

```bash
# 1. Install Playwright
cd backend
source .venv/bin/activate
pip install playwright httpx
playwright install chromium

# 2. Start servers (as above)

# 3. Run browser tests
python scripts/test_rag_improvements.py
```

---

## 📋 Test Plan Summary

### Test 1: Login ✓
**Goal:** Verify authentication works  
**Method:** Login with `support@shopmax.com` / `shopmax2024`  
**Success:** Dashboard/chat visible, session persists

### Test 2: Chat with Citations & Confidence Badge ⭐ (KEY TEST)
**Goal:** Verify streaming, citations, and NEW confidence badge  
**Method:** Ask "What are the known issues with the payment gateway?"  
**Success:**
- Response streams progressively
- Citations appear with source links
- **Confidence badge visible (green/yellow/red) near "Sources"**
- Badge shows percentage like "85% confidence"

### Test 3: Clarification Request ✓
**Goal:** Verify gatekeeper handles ambiguous queries  
**Method:** Send "hi"  
**Success:** System asks for clarification, no hallucinations

### Test 4: Insufficient Evidence ✓
**Goal:** Verify system handles out-of-domain queries  
**Method:** Ask "What is the recipe for chocolate cake?"  
**Success:** "I don't have information" response, 0 citations, low confidence

### Test 5: SSE Confidence & Node Timings ⭐ (KEY TEST)
**Goal:** Verify backend sends confidence + timings in SSE done event  
**Method:** Use DevTools Network tab to inspect `/api/chat` SSE stream  
**Success:**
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

---

## ✅ What Was Improved (To Verify)

### 1. Non-blocking Async Execution ⚡
**What:** `asyncio.to_thread` so event loop isn't blocked  
**Test:** Backend stays responsive during multiple concurrent requests  
**Location:** `backend/app/api/chat.py`

### 2. Graph Caching 🚀
**What:** Compiled graph is singleton, not recompiled per request  
**Test:** First request slower, subsequent faster  
**Location:** `backend/app/agents/graph.py`

### 3. Error Boundaries 🛡️
**What:** Graceful error responses instead of 500s  
**Test:** If node crashes, get user-friendly error  
**Location:** `backend/app/agents/graph.py`

### 4. Node Timing ⏱️
**What:** Each node records execution time  
**Test:** `node_timings` in SSE done event (Test 5)  
**Location:** `backend/app/agents/state.py`, `graph.py`

### 5. Staged Retrieval 🎯
**What:** Query expansion only when initial results weak  
**Test:** Check logs for "Query expansion skipped" vs "Expanding query"  
**Location:** `backend/app/agents/retrieval.py`

### 6. Synthesis Hardening 💪
**What:** Pydantic validation, citation claim-check, token budget  
**Test:** Responses always valid, citations match content  
**Location:** `backend/app/agents/synthesis.py`

### 7. Confidence in SSE 📊
**What:** `done` event carries `confidence` field  
**Test:** See Test 5 - confidence in SSE stream  
**Location:** `backend/app/api/chat.py`, `agents/graph.py`

### 8. Frontend Confidence Badge 🎨
**What:** Colored badge (green/yellow/red) near "Sources"  
**Test:** See Test 2 - visual badge in UI  
**Location:** `frontend/src/components/chat/chat-interface.tsx`

---

## 🎯 Key Things to Verify

### Critical Success Factors:

1. **Confidence Badge Visible** (Test 2)
   - [ ] Badge appears in chat response
   - [ ] Shows percentage (e.g., "85%")
   - [ ] Color matches confidence level
   - [ ] Only shows when citations exist

2. **Confidence in SSE** (Test 5)
   - [ ] `done` event contains `confidence` field
   - [ ] Value is between 0.0 and 1.0
   - [ ] Value is reasonable (0.5-0.95 typical)

3. **Node Timings in SSE** (Test 5)
   - [ ] `done` event contains `node_timings` object
   - [ ] Shows time for gatekeeper, retrieve, synthesis
   - [ ] Timings are reasonable (<10s total)

4. **Streaming Works** (Test 2)
   - [ ] Response appears word-by-word, not all at once
   - [ ] No long delays or freezing
   - [ ] Citations appear after answer

5. **Error Handling** (All Tests)
   - [ ] No 500 errors
   - [ ] Graceful degradation
   - [ ] Helpful error messages

---

## 📊 Expected Performance Benchmarks

Based on the improvements, expect:

| Metric | Target | Acceptable | Slow |
|--------|--------|------------|------|
| Gatekeeper | <0.3s | <0.5s | >0.5s |
| Retrieve | <1.5s | <2.5s | >3s |
| Synthesis | <3s | <5s | >7s |
| **Total** | **<5s** | **<8s** | **>10s** |

**Confidence Ranges:**
- **High (70-100%)**: Strong matches, multiple citations → Green badge
- **Medium (40-69%)**: Some matches, fewer citations → Yellow badge
- **Low (<40%)**: Weak matches, minimal evidence → Red badge

---

## 🐛 Potential Issues to Watch For

### Backend Issues:
- [ ] Confidence not calculated (missing from done event)
- [ ] Node timings not recorded (missing from done event)
- [ ] Graph recompiling every request (slow performance)
- [ ] Event loop blocking (backend freezes during requests)
- [ ] Error boundaries not catching exceptions (500 errors)

### Frontend Issues:
- [ ] Confidence badge not rendering
- [ ] Badge not changing color based on confidence
- [ ] Citations not clickable
- [ ] Streaming not working (all text at once)
- [ ] SSE connection issues

### Integration Issues:
- [ ] Frontend not parsing `confidence` from SSE
- [ ] Confidence calculation incorrect
- [ ] Timings not matching actual performance
- [ ] Citation URLs broken

---

## 📝 Test Report Template

After running tests, fill in `TEST_REPORT.md`:

```markdown
## Test Results Summary

| Test | Status | Pass/Fail | Notes |
|------|--------|-----------|-------|
| 1. Login | ✅ | PASS | Logged in successfully |
| 2. Chat with Citations & Confidence | ✅ | PASS | Badge shows "85% confidence" in green |
| 3. Clarification | ✅ | PASS | System asked for clarification |
| 4. Insufficient Evidence | ✅ | PASS | "I don't have information" + 0 citations |
| 5. SSE Confidence & Timings | ✅ | PASS | Both present in done event |

**Overall Result:** ✅ PASS

## Performance Metrics

| Node | Time (seconds) | Status |
|------|----------------|--------|
| Gatekeeper | 0.234 | ✅ Fast |
| Retrieve | 1.456 | ✅ Fast |
| Synthesis | 3.891 | ✅ Fast |
| **Total** | 5.581 | ✅ Acceptable |

**Confidence Scores:**
- Payment Gateway: 85% (green badge) ✅
- Order Management: 78% (green badge) ✅
```

---

## 🔧 Troubleshooting

### Backend won't start:
```bash
# Check logs
cd backend
tail -f app.log

# Check .env file
cat .env | grep -E 'DATABASE_URL|QDRANT_URL|OPENAI_API_KEY'

# Reinstall dependencies
pip install -e .
```

### Frontend won't start:
```bash
# Reinstall node modules
cd frontend
rm -rf node_modules .next
npm install
npm run dev
```

### Can't login:
```bash
# Reset database (WARNING: deletes data)
cd backend
alembic downgrade base
alembic upgrade head

# Or create user manually
python scripts/create_test_user.py
```

### No confidence badge visible:
1. Check browser console for errors (F12)
2. Verify `confidence` in Network tab SSE response
3. Check `frontend/src/components/chat/chat-interface.tsx` for badge rendering
4. Clear browser cache and reload

---

## 📸 Screenshot Locations

After manual testing, screenshots will be saved to:

- `/tmp/test1_logged_in.png` - Login success
- `/tmp/test2_chat_response.png` - **Chat with confidence badge** ⭐
- `/tmp/test3_clarification.png` - Clarification request
- `/tmp/test4_insufficient.png` - Insufficient evidence
- `/tmp/test5_sse_network.png` - **SSE done event with confidence** ⭐

---

## ✨ Success Criteria

The testing is successful if:

1. ✅ All 5 tests pass
2. ✅ Confidence badge is visible and accurate (Test 2)
3. ✅ SSE done event contains confidence + node_timings (Test 5)
4. ✅ No critical errors (500s, crashes, freezes)
5. ✅ Performance is acceptable (<8s total for typical queries)
6. ✅ All 8 improvements are verifiable in code/behavior

---

## 📞 Next Steps

### To Execute Tests:

1. **Start the servers** (backend, frontend, services)
2. **Run API test:** `./backend/scripts/test_api.sh`
3. **Open browser:** http://localhost:3000
4. **Follow TEST_REPORT.md** for manual UI tests
5. **Take screenshots** of key tests (2 and 5)
6. **Fill in TEST_REPORT.md** with results
7. **Review** any issues found

### If Tests Fail:

1. Check backend logs for errors
2. Verify environment variables (.env)
3. Check browser console for frontend errors
4. Review Network tab for SSE stream content
5. Compare code changes against improvement checklist
6. Refer to troubleshooting section above

---

## 📚 Reference Files

### Test Artifacts:
- `backend/scripts/test_api.sh` - Automated API tests
- `backend/scripts/test_rag_improvements.py` - Automated browser tests
- `TEST_REPORT.md` - Manual testing guide

### Code Changes to Review:
- `backend/app/agents/graph.py` - Graph caching, error boundaries, node timing
- `backend/app/agents/retrieval.py` - Staged retrieval
- `backend/app/agents/synthesis.py` - Synthesis hardening
- `backend/app/api/chat.py` - Non-blocking execution, SSE confidence
- `frontend/src/components/chat/chat-interface.tsx` - Confidence badge
- `frontend/src/hooks/use-chat-stream.ts` - SSE parsing
- `frontend/src/types/index.ts` - Type definitions

---

## 🎉 Conclusion

You now have:

✅ **Automated API test script** - Tests backend without browser  
✅ **Comprehensive test report template** - Manual testing guide  
✅ **Python browser test script** - Automated UI testing (if setup)  
✅ **Detailed documentation** - This file!  

**Ready to test!** Start the servers and run the tests following the instructions above.

Good luck! 🚀
