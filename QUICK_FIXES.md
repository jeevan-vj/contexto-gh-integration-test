# Quick Fixes for Contexto RAG Improvements

This file contains the exact code changes needed to fix the 3 critical issues.

---

## Fix 1: Add Confidence to SSE Done Event (CRITICAL)

**File:** `backend/app/api/chat.py`

### Change 1A: Update `_stream_solution` function (lines 144-163)

**FIND:**
```python
async def _stream_solution(data: dict) -> AsyncGenerator[bytes, None]:
    answer = data.get("answer", "")
    citations = data.get("citations", [])

    safe_answer = redact_pii(answer)
    logger.info("streaming_started", answer_length=len(safe_answer), citation_count=len(citations))

    token_count = 0
    for token in safe_answer.split(" "):
        payload = {"type": "token", "payload": {"text": token + " "}}
        yield f"data: {json.dumps(payload)}\n\n".encode("utf-8")
        token_count += 1

    for citation in citations:
        payload = {"type": "citation", "payload": citation}
        yield f"data: {json.dumps(payload)}\n\n".encode("utf-8")

    yield b'data: {"type":"done","payload":{}}\n\n'
    logger.info("streaming_complete", token_count=token_count, citation_count=len(citations))
```

**REPLACE WITH:**
```python
async def _stream_solution(data: dict, node_timings: dict | None = None) -> AsyncGenerator[bytes, None]:
    answer = data.get("answer", "")
    citations = data.get("citations", [])

    safe_answer = redact_pii(answer)
    logger.info("streaming_started", answer_length=len(safe_answer), citation_count=len(citations))

    token_count = 0
    for token in safe_answer.split(" "):
        payload = {"type": "token", "payload": {"text": token + " "}}
        yield f"data: {json.dumps(payload)}\n\n".encode("utf-8")
        token_count += 1

    for citation in citations:
        payload = {"type": "citation", "payload": citation}
        yield f"data: {json.dumps(payload)}\n\n".encode("utf-8")

    # Include confidence and node_timings in done event
    done_payload = {
        "confidence": data.get("confidence", 0.0),
    }
    if node_timings:
        done_payload["node_timings"] = node_timings
    
    yield f'data: {json.dumps({"type":"done","payload":done_payload})}\n\n'.encode("utf-8")
    logger.info("streaming_complete", token_count=token_count, citation_count=len(citations))
```

### Change 1B: Pass node_timings to _stream_solution (line 268)

**FIND:**
```python
    return StreamingResponse(_stream_solution(result["final_answer"]), media_type="text/event-stream")
```

**REPLACE WITH:**
```python
    return StreamingResponse(
        _stream_solution(result["final_answer"], result.get("node_timings")),
        media_type="text/event-stream"
    )
```

---

## Fix 2: Use Cached Graph (HIGH PRIORITY)

**File:** `backend/app/api/chat.py`

### Change 2A: Fix import (line 14)

**FIND:**
```python
from app.agents.graph import compile_graph
```

**REPLACE WITH:**
```python
from app.agents.graph import get_graph
```

### Change 2B: Use get_graph() instead of compile_graph() (line 236)

**FIND:**
```python
    agent = compile_graph()
```

**REPLACE WITH:**
```python
    agent = get_graph()
```

---

## Fix 3: Non-blocking Graph Execution (CRITICAL)

**File:** `backend/app/api/chat.py`

### Change 3A: Add asyncio import (top of file, after line 5)

**ADD THIS LINE AFTER:**
```python
from datetime import datetime
```

**ADD:**
```python
import asyncio
```

### Change 3B: Make graph execution non-blocking (lines 236-243)

**FIND:**
```python
    agent = get_graph()
    result = agent.invoke({
        "message": payload.message,
        "tenant_id": payload.tenant_id,
        "project_id": payload.project_id,
        "chat_history": chat_history,
        "attachments": processed_attachments,
    })
```

**REPLACE WITH:**
```python
    agent = get_graph()
    state_dict = {
        "message": payload.message,
        "tenant_id": payload.tenant_id,
        "project_id": payload.project_id,
        "chat_history": chat_history,
        "attachments": processed_attachments,
    }
    result = await asyncio.to_thread(agent.invoke, state_dict)
```

---

## Complete Fixed File (For Reference)

Here's the complete updated `chat.py` with all fixes applied:

**Key sections changed:**
1. Import asyncio
2. Import get_graph instead of compile_graph
3. _stream_solution signature includes node_timings
4. Done event includes confidence and node_timings
5. agent = get_graph() instead of compile_graph()
6. result = await asyncio.to_thread(agent.invoke, state_dict)
7. StreamingResponse passes node_timings

See below for the complete file (lines that changed are marked with # CHANGED):

```python
import asyncio  # CHANGED: Added import
import json
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime
from pathlib import Path

import structlog
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.attachments import process_attachments
from app.agents.graph import get_graph  # CHANGED: Was compile_graph
from app.api.deps import get_current_user, get_db
from app.config import get_settings
from app.logging import get_logger
from app.models.db import ChatMessageDB, ChatSession, Tenant
from app.models.schemas import ChatAttachmentOut, ChatRequest
from app.security.guardrails import redact_pii, redact_tenant_leaks
from app.security.tenant import enforce_tenant_access


router = APIRouter(prefix="/api", tags=["chat"])
logger = get_logger(__name__)

# ... (rest of file unchanged until _stream_solution) ...

async def _stream_solution(data: dict, node_timings: dict | None = None) -> AsyncGenerator[bytes, None]:  # CHANGED: Added node_timings param
    answer = data.get("answer", "")
    citations = data.get("citations", [])

    safe_answer = redact_pii(answer)
    logger.info("streaming_started", answer_length=len(safe_answer), citation_count=len(citations))

    token_count = 0
    for token in safe_answer.split(" "):
        payload = {"type": "token", "payload": {"text": token + " "}}
        yield f"data: {json.dumps(payload)}\n\n".encode("utf-8")
        token_count += 1

    for citation in citations:
        payload = {"type": "citation", "payload": citation}
        yield f"data: {json.dumps(payload)}\n\n".encode("utf-8")

    # CHANGED: Include confidence and node_timings in done event
    done_payload = {
        "confidence": data.get("confidence", 0.0),
    }
    if node_timings:
        done_payload["node_timings"] = node_timings
    
    yield f'data: {json.dumps({"type":"done","payload":done_payload})}\n\n'.encode("utf-8")
    logger.info("streaming_complete", token_count=token_count, citation_count=len(citations))


@router.post("/chat")
async def chat(payload: ChatRequest, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)) -> StreamingResponse:
    # ... (setup code unchanged) ...
    
    # Process attachments if present
    processed_attachments: list[dict] = []
    attachments_json_str: str | None = None
    if payload.attachments:
        settings = get_settings()
        processed_attachments = process_attachments(
            [a.model_dump() for a in payload.attachments],
            settings.local_storage_dir,
        )
        attachments_json_str = json.dumps([a.model_dump() for a in payload.attachments])

    agent = get_graph()  # CHANGED: Was compile_graph()
    
    # CHANGED: Non-blocking graph execution
    state_dict = {
        "message": payload.message,
        "tenant_id": payload.tenant_id,
        "project_id": payload.project_id,
        "chat_history": chat_history,
        "attachments": processed_attachments,
    }
    result = await asyncio.to_thread(agent.invoke, state_dict)

    tenant_names = db.scalars(select(Tenant.name).where(~Tenant.id.in_(current_user["tenant_ids"]))).all()
    final_answer = result["final_answer"].get("answer", "")
    result["final_answer"]["answer"] = redact_tenant_leaks(final_answer, list(tenant_names))
    
    # Auto-save messages to session if session_id provided
    if payload.session_id:
        safe_answer = redact_pii(result["final_answer"]["answer"])
        _save_messages_to_session(
            db=db,
            session_id=payload.session_id,
            user_id=current_user["id"],
            user_message=payload.message,
            assistant_message=safe_answer,
            parent_message_id=payload.parent_message_id,
            attachments_json=attachments_json_str,
        )

    logger.info(
        "chat_response_ready",
        confidence=result["final_answer"].get("confidence"),
        citation_count=len(result["final_answer"].get("citations", [])),
    )

    # CHANGED: Pass node_timings to _stream_solution
    return StreamingResponse(
        _stream_solution(result["final_answer"], result.get("node_timings")),
        media_type="text/event-stream"
    )
```

---

## Testing After Fixes

1. **Restart backend:**
   ```bash
   cd backend
   # Kill current process (Ctrl+C)
   uvicorn app.main:app --reload --port 8000
   ```

2. **Test confidence badge:**
   - Open http://localhost:3000
   - Login: support@shopmax.com / shopmax2024
   - Ask: "What are the known issues with the payment gateway?"
   - Expected: Green badge showing "~85% confidence" next to "Sources"

3. **Test SSE done event:**
   - Open DevTools Network tab
   - Send message
   - Check Response tab for done event with confidence and node_timings

4. **Test performance:**
   - Send first message (may be slower - compiling graph)
   - Send second message (should be ~500ms faster - cached graph)

---

## Summary

**Total Changes:**
- 1 new import (asyncio)
- 1 changed import (get_graph instead of compile_graph)
- 1 function signature change (_stream_solution)
- 1 done event payload change (include confidence + node_timings)
- 1 function call change (get_graph instead of compile_graph)
- 1 async execution change (asyncio.to_thread)
- 1 StreamingResponse argument change (pass node_timings)

**Lines Changed:** ~15 lines in one file

**Time to Apply:** 5-10 minutes

**Impact:** Enables 3/3 critical features (confidence badge, cached graph, non-blocking execution)
