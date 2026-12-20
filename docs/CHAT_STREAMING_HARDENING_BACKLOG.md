# Chat streaming hardening backlog

Last updated: 2026-12-14

This backlog fixes the gaps found when comparing Contexto's chat streaming path with [t3code](https://github.com/pingdotgg/t3code) (commit `ef54fc1e`). Each item is a PR-sized slice with acceptance criteria, the failing tests to write first, an implementation guide pinned to current code, and verification steps.

The three P0 items fix correctness and security defects in the current stream. Do them first, in order. The P1 and P2 items make a turn durable, observable, and resumable.

## Why this matters for the product

During an incident an engineer reads the streamed answer. Today that streamed text can differ from the cited, verified answer that gets saved, can skip PII and tenant-leak redaction, and is lost on reload or Stop. Grounding and isolation are invariants (see `.cursor/rules/project-goal-guardrails.mdc`), so the stream has to carry the same guarantees as the saved answer.

## How to use this backlog

Follow the same process as [`STABILITY_HARDENING_BACKLOG.md`](STABILITY_HARDENING_BACKLOG.md):

1. Pick the lowest-numbered `todo` item whose dependencies are `done`.
2. Set it to `in_progress` and add a progress-log line.
3. Write the listed tests first. Run them and confirm they fail for the stated reason.
4. Implement the smallest change that turns them green.
5. Run the verification commands and record results in the progress log.
6. Update the docs listed in the item. Set status to `done`.

Status values: `todo`, `in_progress`, `blocked`, `done`, `deferred`. Priority values match the stability backlog (`P0` critical, `P1` high impact, `P2` medium, `P3` polish).

## Current flow (baseline)

```
POST /api/chat
  └─ _stream_chat_response (backend/app/api/chat.py:283)
       ├─ queue.Queue shared via config["configurable"]["stream_queue"]
       ├─ asyncio.to_thread(agent.invoke)            # worker thread, not cancellable
       ├─ loop: queue.get(timeout=0.5) → SSE frame   # one frame per LLM chunk
       ├─ None sentinel → await task                 # sentinel comes from synthesis
       ├─ citation events, then _save_messages_to_session
       └─ done
```

Graph order after synthesis: `synthesis → verify → (retrieve | mode_router → mode node) → END` (`backend/app/agents/graph.py:185-212`).

## Dependency map

```mermaid
flowchart LR
  S001[STREAM-001 route owns lifecycle] --> S002[STREAM-002 redact streamed tokens]
  S001 --> S003[STREAM-003 cooperative cancel]
  S001 --> S009[STREAM-009 token coalescing]
  S002 --> S004[STREAM-004 durable turns]
  S003 --> S004
  S001 --> S005[STREAM-005 heartbeat and headers]
  S001 --> S006[STREAM-006 typed provider errors]
  S004 --> S006R[STREAM-006 retry button]
  S001 --> S007[STREAM-007 v1 adapter errors and final mode]
  S004 --> S008[STREAM-008 run ids and resume]
  S005 --> S008
  S004 --> S010[STREAM-010 frontend history reconcile]
  S001 --> S011[STREAM-011 recorded stream fixtures]
```

## Shared invariants (all items)

- The SSE contract stays additive. Existing events (`status`, `agent_step`, `token`, `citation`, `done`, `error`) keep their payloads. New events need a case in `dispatchStreamEvent` (`frontend/src/lib/chat-stream-client.ts:31`), which ends in `assertNever`, and a member in `StreamEvent` (`frontend/src/types/index.ts:116`).
- Persist before `done`. A `done` event must never reference a row that is not committed.
- Text the user sees passes the same redaction as the saved answer: `redact_tenant_leaks`, then `redact_pii` (`backend/app/security/guardrails.py`).
- Partial, failed, or interrupted assistant text must never feed incident memory (`backend/app/api/incident_memory.py`, `backend/app/ingestion/chat_ingest.py`) or the next turn's chat history.
- Tenant access is re-checked on every new endpoint. Foreign runs return 404, not 403.
- Background work uses its own `SessionLocal()` and closes it in `finally` (AGENTS.md "Invariants that need judgement").

## Shared test helper (create in STREAM-001)

Create `backend/tests/streaming_helpers.py`. Later items reuse it.

```python
"""Test doubles for chat streaming tests."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass


@dataclass
class FakeChunk:
    content: str


class FakeStreamingLLM:
    """Stands in for a LangChain chat model's .stream()."""

    def __init__(
        self,
        chunks: list[str],
        *,
        delay_s: float = 0.0,
        raise_after: int | None = None,
        exc: Exception | None = None,
        endless: bool = False,
    ) -> None:
        self.chunks = chunks
        self.delay_s = delay_s
        self.raise_after = raise_after
        self.exc = exc or RuntimeError("provider exploded")
        self.endless = endless
        self.yielded = 0
        self.closed = threading.Event()

    def stream(self, _messages) -> Iterator[FakeChunk]:
        try:
            index = 0
            while True:
                if self.raise_after is not None and self.yielded >= self.raise_after:
                    raise self.exc
                if index >= len(self.chunks):
                    if not self.endless:
                        return
                    index = 0
                if self.delay_s:
                    time.sleep(self.delay_s)
                self.yielded += 1
                yield FakeChunk(self.chunks[index])
                index += 1
        finally:
            self.closed.set()


class FakeRequest:
    """Minimal Request double for _stream_chat_response."""

    def __init__(self, disconnect_after_polls: int | None = None) -> None:
        self.polls = 0
        self.disconnect_after_polls = disconnect_after_polls

    async def is_disconnected(self) -> bool:
        self.polls += 1
        return self.disconnect_after_polls is not None and self.polls > self.disconnect_after_polls


def parse_sse(raw: bytes | str) -> list[dict]:
    """Return [{"id": str | None, "type": str, "payload": dict, "comment": str | None}, ...]."""
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    frames: list[dict] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        frame: dict = {"id": None, "type": None, "payload": None, "comment": None}
        for line in block.split("\n"):
            if line.startswith(":"):
                frame["comment"] = line[1:].strip()
            elif line.startswith("id:"):
                frame["id"] = line[3:].strip()
            elif line.startswith("data:"):
                event = json.loads(line[5:].strip())
                frame["type"] = event["type"]
                frame["payload"] = event["payload"]
        frames.append(frame)
    return frames


async def collect(gen) -> list[dict]:
    chunks = [chunk async for chunk in gen]
    return parse_sse(b"".join(chunks))
```

---

## STREAM-001: Route owns the stream lifecycle

- Priority: `P0`
- Status: `done` (2026-12-15)
- Depends on: none
- Area: Chat API, LangGraph streaming
- Target files:
  - `backend/app/api/chat.py`
  - `backend/app/agents/synthesis.py`
  - `backend/app/agents/stream_events.py`
  - `backend/app/agents/state.py`
  - `frontend/src/types/index.ts`
  - `frontend/src/lib/chat-stream-client.ts`
  - `frontend/src/hooks/use-chat-stream.ts`
  - `backend/tests/streaming_helpers.py` (new)
  - `backend/tests/test_chat_stream_lifecycle.py` (new)

**Problem.** `_invoke_llm_streaming` pushes `None` into the shared queue in its `finally` block (`synthesis.py:924`). The route treats `None` as end of stream and blocks on `await task` without reading the queue again (`chat.py:358-363`). The graph keeps running after synthesis, so:

1. `status` and `agent_step` events from `verify`, `mode_router`, and mode nodes are queued and never sent.
2. When verify fails, `route_after_verify` returns to `retrieve` (`verify.py:261-266`). The second synthesis pass streams into a queue nobody reads. `done.answer` then holds the second-pass answer while the user watched the first.
3. Verify strips unsupported claims from the answer (`verify.py:235-238`) and `policy_compliance_node` can replace it (`mode_nodes.py:283-289`). The streamed text and the saved text differ with no signal to the client.
4. While blocked on `await task`, the route stops polling `request.is_disconnected()`.

**User story.** As an engineer reading an answer during an incident, I see every pipeline step, and I know when the answer I watched was replaced by a verified one.

**Acceptance criteria.**

- AC1: Every `status` and `agent_step` event emitted by any node, including `verify` and mode nodes, reaches the client before `done`.
- AC2: Synthesis no longer emits an end-of-stream sentinel. The route alone ends the read loop, when the graph thread finishes.
- AC3: When synthesis starts a second or later pass (`verify_pass > 0`), the client receives `answer_reset` before the new pass's tokens: `{"reason": "verify_retry", "pass": <int>}`.
- AC4: `done` includes `answer_revised: true` when the final saved answer differs from the streamed text after whitespace normalization, otherwise `false`.
- AC5: The route keeps polling for disconnects until the graph thread finishes.
- AC6: The frontend clears the live answer buffer on `answer_reset`, and the saved assistant message uses `done.answer` (current behavior at `use-chat-stream.ts:254-255` stays).
- AC7: Existing tests in `backend/tests/test_api_chat.py` and `backend/tests/test_synthesis_streaming.py` still pass (update only the ones that assert the `None` sentinel).

**Contract changes.**

- New SSE event `answer_reset` with payload `{reason: "verify_retry", pass: number}`.
- New `done` field `answer_revised: boolean`.

**Implementation guide.**

1. In `stream_events.py`, add the end marker and the reset event:

   ```python
   class _StreamEnd:
       pass


   STREAM_END = _StreamEnd()


   def is_stream_end(item: Any) -> bool:
       return item is STREAM_END


   def emit_answer_reset(stream_queue: queue.Queue | None, pass_number: int) -> None:
       if stream_queue is None:
           return
       stream_queue.put({"event": "answer_reset", "reason": "verify_retry", "pass": pass_number})


   def is_answer_reset_event(item: Any) -> bool:
       return isinstance(item, dict) and item.get("event") == "answer_reset"
   ```

   Move `import json` in `format_sse` to the top of the module (ruff `PLC0415`).

2. In `synthesis.py`, delete `token_queue.put(None)` at line 924. Keep the trailing-text and JSON-answer pushes.

3. In `synthesis_node`, before `_invoke_llm_streaming` (around line 1057), emit the reset when this is a retry pass:

   ```python
   verify_pass = int(state.get("verify_pass") or 0)
   if verify_pass > 0:
       emit_answer_reset(token_queue, verify_pass)
   ```

   `verify_node` increments `verify_pass` before routing back to retrieve (`verify.py:213`), so synthesis sees `verify_pass >= 1` on the retry.

4. In `chat.py`, wrap the graph call so the end marker comes from the thread that runs the graph:

   ```python
   def _invoke_graph_to_queue(agent, invoke_input: dict, config: dict, stream_queue: queue.Queue) -> dict:
       try:
           return agent.invoke(invoke_input, config)
       finally:
           stream_queue.put(STREAM_END)
   ```

   Start it with `asyncio.to_thread(_invoke_graph_to_queue, agent, invoke_input, config, stream_queue)`.

5. Rewrite the read loop in `_stream_chat_response` (lines 310-366):

   ```python
   streamed_text = ""
   while True:
       if await request.is_disconnected():
           logger.info("chat_stream_client_disconnected", streamed_chars=len(streamed_text))
           return
       try:
           item = await asyncio.to_thread(stream_queue.get, True, 0.5)
       except queue.Empty:
           continue
       if is_stream_end(item):
           break
       if is_answer_reset_event(item):
           streamed_text = ""
           yield format_sse("answer_reset", {"reason": item["reason"], "pass": item["pass"]})
           continue
       if is_status_event(item):
           ...  # unchanged
           continue
       if is_agent_step_event(item):
           ...  # unchanged
           continue
       received_any_token = True
       streamed_text += item
       yield format_sse("token", {"text": item})

   try:
       result = await task
   except asyncio.CancelledError:
       return
   except Exception as exc:
       logger.error("chat_invoke_failed", error=str(exc), exc_info=True)
       yield _sse_error("STREAM_FAILED", "Something went wrong while processing your question.")
       return
   ```

   Keep the word-split fallback when `received_any_token` is false and the result has an answer. Move it after `result = await task`.

6. Compute `answer_revised` next to `done_payload`:

   ```python
   def _normalize_ws(text: str) -> str:
       return " ".join(text.split())

   done_payload["answer_revised"] = bool(streamed_text) and _normalize_ws(streamed_text) != _normalize_ws(safe_answer)
   ```

   After STREAM-002 lands, compare against the redacted streamed text instead of the raw one.

7. Frontend:
   - Add `| { type: "answer_reset"; payload: { reason: "verify_retry"; pass: number } }` to `StreamEvent` and `answer_revised?: boolean` to `DonePayload`.
   - Add `onAnswerReset` to `ParsedStreamCallbacks` and a `case "answer_reset"` in `dispatchStreamEvent`.
   - In `use-chat-stream.ts`, handle it: set `fullAnswer = ""`, cancel pending token flushes, and call `streamStore.getState().setAnswer("")`. Show a status line "Re-checking evidence…" through `enqueue({ statusMessage })`.
   - Deferred to STREAM-010: the "Revised after verification" note on the saved message. The transcript rehydrates from the session store after every `done`, which drops any live-only field, so the note would vanish until STREAM-010 lands.

**Tests (write first).**

| Test | File | Fails today because | AC |
| --- | --- | --- | --- |
| `test_invoke_llm_streaming_does_not_emit_end_sentinel` | `test_synthesis_streaming.py` | `None` is in the queue after streaming | AC2 |
| `test_events_after_synthesis_reach_client` | `test_chat_stream_lifecycle.py` | Fake `invoke` calls the real `_invoke_llm_streaming` with `FakeStreamingLLM`, then emits a `verify` agent step and a `mode_router` status. Today those frames are missing | AC1 |
| `test_verify_retry_emits_answer_reset_then_second_pass_tokens` | `test_chat_stream_lifecycle.py` | Fake `invoke` streams pass 1, emits reset, streams pass 2. Today pass 2 tokens never arrive | AC3 |
| `test_done_answer_revised_true_when_final_differs` | `test_chat_stream_lifecycle.py` | Field does not exist | AC4 |
| `test_done_answer_revised_false_when_same` | `test_chat_stream_lifecycle.py` | Field does not exist | AC4 |
| `test_disconnect_detected_while_graph_finishes_after_tokens` | `test_chat_stream_lifecycle.py` | Use `FakeRequest(disconnect_after_polls=…)` and a fake `invoke` that sleeps after the last token. Today the route is stuck in `await task` | AC5 |
| `dispatches answer_reset` | `frontend/src/lib/chat-stream-client.test.ts` | Unknown event hits `assertNever` | AC6 |
| `answer_reset clears live answer` | `frontend/src/hooks/use-chat-stream.test.ts` (or store test) | No handler | AC6 |

Pattern for the route-level tests, calling the generator directly:

```python
from app.api.chat import _stream_chat_response
from app.agents.synthesis import _invoke_llm_streaming
from app.agents.stream_events import emit_agent_step, emit_status
from tests.streaming_helpers import FakeRequest, FakeStreamingLLM, collect


class _FakeGraph:
    def invoke(self, _input, config):
        q = config["configurable"]["stream_queue"]
        llm = FakeStreamingLLM(["Restart ", "the ", "payment ", "worker."])
        _invoke_llm_streaming(llm, "sys", "user", [], settings, q)
        emit_agent_step(q, "verify", "Verification passed", {"faithfulness": 0.9})
        emit_status(q, "mode_router")
        return {"final_answer": {"answer": "Restart the payment worker.", "confidence": 0.9, "citations": []}}


async def test_events_after_synthesis_reach_client(db, test_user_principal):
    frames = await collect(_stream_chat_response(
        agent=_FakeGraph(), invoke_input={}, tenant_names=[], db=db,
        payload=ChatRequest(message="why", tenant_id=1), current_user=test_user_principal,
        attachments_json_str=None, request=FakeRequest(),
    ))
    types = [f["type"] for f in frames]
    assert "agent_step" in types
    assert any(f["type"] == "status" and f["payload"]["stage"] == "mode_router" for f in frames)
    assert types[-1] == "done"
```

Use `get_settings()` for `settings`, and the existing `conftest.py` fixtures for `db` and the principal.

**Verify.**

```bash
cd backend && source .venv/bin/activate
pytest tests/test_chat_stream_lifecycle.py tests/test_synthesis_streaming.py tests/test_api_chat.py -v
cd ../frontend && npm run test -- chat-stream-client use-chat-stream
```

Manual, on the isolated stack (`./start-dev.sh`, :3100/:8100):

1. Set `RAG_MAX_VERIFY_PASSES=1` and a low `RAG_VERIFY_FAITHFULNESS_THRESHOLD` (for example `0.99`) so verify retries.
2. Ask a ShopMax question. In DevTools > Network > `chat` > EventStream, confirm `agent_step` (verify), `answer_reset`, a second run of `token` frames, then `done` with `answer_revised`.

**Edge cases.** Clarify path has no synthesis; unchanged. `error_node` set mid-graph: the marker still arrives because the wrapper's `finally` runs. A graph exception: the marker arrives, then `await task` raises and the route emits `STREAM_FAILED`.

**Out of scope.** Cancelling the graph (STREAM-003). Redaction of streamed tokens (STREAM-002).

**Docs to update.** `docs/API.md` "Chat" (new event and field), `.cursor/rules/chat-streaming-workflow.mdc` event list.

---

## STREAM-002: Redact streamed tokens

- Priority: `P0`
- Status: `done` (2026-12-18)
- Depends on: STREAM-001
- Area: Security, chat API
- Target files:
  - `backend/app/security/guardrails.py`
  - `backend/app/security/stream_redactor.py` (new)
  - `backend/app/api/chat.py`
  - `backend/tests/test_stream_redactor.py` (new)
  - `backend/tests/test_chat_stream_lifecycle.py`

**Problem.** The route yields raw LLM text as `token` frames (`chat.py:366`). PII redaction (`redact_pii`) and tenant-name redaction (`redact_tenant_leaks`) run only on the final answer (`chat.py:382-384`). A user can read an email address, card-like number, or another tenant's name in the live stream that the saved answer redacts. `AGENTS.md` states PII redaction applies to chat responses, and the stream breaks that.

**User story.** As a tenant admin, I need the live stream to meet the same redaction rules as the saved answer, so a streamed reply cannot leak PII or another tenant's name.

**Acceptance criteria.**

- AC1: Text in `token` frames is redacted with `redact_tenant_leaks(..., tenant_names)` then `redact_pii`, the same order as the final answer.
- AC2: A pattern split across LLM chunks (for example `jane.doe@` then `shopmax.com`) is redacted. No partial value reaches the client.
- AC3: The concatenation of all `token` frames for a pass equals `redact_pii(redact_tenant_leaks(raw_pass_text))`.
- AC4: Held-back text is flushed at the end of the stream and discarded on `answer_reset`.
- AC5: Added latency to visible text is bounded by the holdback window (default 64 characters, or the longest forbidden tenant name plus 1 if that is longer).
- AC6: `answer_revised` (STREAM-001) compares the redacted streamed text with `safe_answer`.

**Implementation guide.**

1. In `guardrails.py`, expose span finding without changing current function behavior:

   ```python
   def pii_spans(text: str) -> list[tuple[int, int]]:
       return [match.span() for pattern in PII_PATTERNS for match in pattern.finditer(text)]


   def tenant_name_spans(text: str, forbidden_names: list[str]) -> list[tuple[int, int]]:
       spans: list[tuple[int, int]] = []
       for name in forbidden_names:
           if name:
               spans.extend(m.span() for m in re.finditer(re.escape(name), text, flags=re.IGNORECASE))
       return spans
   ```

2. Create `stream_redactor.py`:

   ```python
   """Incremental redaction for streamed answer text."""

   from __future__ import annotations

   from app.security.guardrails import pii_spans, redact_pii, redact_tenant_leaks, tenant_name_spans

   DEFAULT_HOLDBACK_CHARS = 64


   class StreamRedactor:
       def __init__(self, forbidden_names: list[str], holdback: int = DEFAULT_HOLDBACK_CHARS) -> None:
           self._names = [n for n in forbidden_names if n]
           longest = max((len(n) for n in self._names), default=0)
           self._holdback = max(holdback, longest + 1)
           self._pending = ""
           self.emitted = ""

       def feed(self, text: str) -> str:
           self._pending += text
           cut = self._safe_cut()
           if cut <= 0:
               return ""
           released, self._pending = self._pending[:cut], self._pending[cut:]
           return self._emit(released)

       def flush(self) -> str:
           released, self._pending = self._pending, ""
           return self._emit(released) if released else ""

       def reset(self) -> None:
           self._pending = ""
           self.emitted = ""

       def _emit(self, raw: str) -> str:
           safe = redact_pii(redact_tenant_leaks(raw, self._names))
           self.emitted += safe
           return safe

       def _safe_cut(self) -> int:
           limit = len(self._pending) - self._holdback
           if limit <= 0:
               return 0
           cut = 0
           for index in range(limit, 0, -1):
               if self._pending[index - 1].isspace():
                   cut = index
                   break
           spans = pii_spans(self._pending) + tenant_name_spans(self._pending, self._names)
           moved = True
           while cut and moved:
               moved = False
               for start, end in spans:
                   if start < cut < end:
                       cut = start
                       moved = True
           return cut
   ```

   `redact_pii` logs a warning per call with a redaction. That is acceptable. If log volume becomes a problem, add a `log: bool = True` parameter rather than removing the log.

3. In `_stream_chat_response`, create `redactor = StreamRedactor(tenant_names)` before the loop.
   - Token: `safe = redactor.feed(item)`; yield a `token` frame only when `safe` is non-empty.
   - `answer_reset`: call `redactor.reset()` before yielding the reset frame.
   - `STREAM_END`: `tail = redactor.flush()`; yield it as a final `token` frame if non-empty.
   - Replace `streamed_text` with `redactor.emitted` everywhere (including `answer_revised`).

**Tests (write first).**

| Test | Fails today because | AC |
| --- | --- | --- |
| `test_redactor_masks_email_split_across_chunks` | Module does not exist | AC2 |
| `test_redactor_masks_card_number_with_spaces_split_across_chunks` | Module does not exist | AC2 |
| `test_redactor_masks_forbidden_tenant_name_split_across_chunks` | Module does not exist | AC1, AC2 |
| `test_redactor_concat_equals_batch_redaction` (property-style loop over random chunk splits of a fixed text with PII) | Module does not exist | AC3 |
| `test_redactor_reset_discards_pending` | Module does not exist | AC4 |
| `test_stream_tokens_are_redacted` (route level, fake graph streams `"Email jane@shopmax.com now"` split in three chunks) | Raw email appears in a `token` frame | AC1 |

**Verify.**

```bash
cd backend && pytest tests/test_stream_redactor.py tests/test_chat_stream_lifecycle.py -v
```

Manual: ingest a doc containing `ops-lead@example.com` into a dev project, ask a question whose answer quotes it, and confirm the EventStream shows `[REDACTED]` in `token` frames.

**Edge cases.** Answers shorter than the holdback appear at the end in one frame; fine. Code blocks with long runs and no whitespace: the cut falls back to 0 until whitespace or flush; output is delayed, not lost.

**Out of scope.** New PII patterns. Redacting `agent_step.data` (these carry metrics, not answer text; revisit if that changes).

**Docs to update.** `AGENTS.md` "Security Considerations": streamed tokens are redacted with a holdback window. `docs/engineering/issues.md`: entry for the stream redaction bypass.

---

## STREAM-003: Cooperative cancellation on Stop and disconnect

- Priority: `P0`
- Status: `done` (2026-12-18)
- Depends on: STREAM-001
- Area: Chat API, LangGraph, cost
- Target files:
  - `backend/app/agents/stream_events.py`
  - `backend/app/agents/graph.py`
  - `backend/app/agents/synthesis.py`
  - `backend/app/api/chat.py`
  - `backend/tests/test_chat_cancellation.py` (new)

**Problem.** On disconnect the route calls `task.cancel()` (`chat.py:313`, `chat.py:458-460`). Cancelling an `asyncio.to_thread` task does not stop the worker thread, so `agent.invoke` and `llm.stream` run to completion and the provider bills the full answer. Clicking Stop in the UI only aborts the fetch (`use-chat-stream.ts:132-139`).

**User story.** As an operator, when a user clicks Stop or closes the tab, I want generation to stop within about a second so we do not pay for, or queue behind, unused answers.

**Acceptance criteria.**

- AC1: A per-request `threading.Event` (`cancel_event`) is passed in `config["configurable"]`.
- AC2: The route sets `cancel_event` when it detects a disconnect, when the generator is cancelled, and in `finally` if the graph thread has not finished.
- AC3: `_invoke_llm_streaming` checks the event on every chunk, stops reading, closes the provider stream, and raises `ChatCancelled`. No trailing text is pushed after a cancel.
- AC4: `_safe_node` checks the event before running a node and re-raises `ChatCancelled` instead of converting it into `SAFE_ERROR_RESPONSE`.
- AC5: After the event is set, the graph thread exits within 1 second plus the duration of any non-streaming LLM call already in flight.
- AC6: A log line `chat_run_cancelled` records `node`, `elapsed_ms`, and `streamed_chars`.
- AC7: No assistant message is saved for a cancelled turn (STREAM-004 changes this to an `interrupted` row).

**Implementation guide.**

1. In `stream_events.py`:

   ```python
   class ChatCancelled(Exception):
       """Raised inside the graph when the chat request was cancelled."""


   def get_cancel_event(config: dict | None) -> threading.Event | None:
       if not config:
           return None
       return (config.get("configurable") or {}).get("cancel_event")


   def raise_if_cancelled(config: dict | None) -> None:
       event = get_cancel_event(config)
       if event is not None and event.is_set():
           raise ChatCancelled()
   ```

2. In `graph.py` `_safe_node.wrapper`:

   ```python
   def wrapper(state: AgentState) -> AgentState:
       config = get_config()
       raise_if_cancelled(config)
       timings = dict(state.get("node_timings") or {})
       start = time.perf_counter()
       emit_status(get_stream_queue(config), name)
       try:
           result = fn(state)
           ...
       except ChatCancelled:
           logger.info("chat_run_cancelled", node=name, elapsed_ms=round((time.perf_counter() - start) * 1000, 1))
           raise
       except Exception as exc:
           ...  # unchanged
   ```

3. In `synthesis.py`, give `_invoke_llm_streaming` a `cancel_event: threading.Event | None = None` parameter and pass `get_cancel_event(config)` from `synthesis_node`:

   ```python
   stream = llm.stream(messages)
   cancelled = False
   try:
       for chunk in stream:
           if cancel_event is not None and cancel_event.is_set():
               cancelled = True
               raise ChatCancelled()
           ...  # unchanged delta logic
   finally:
       close = getattr(stream, "close", None)
       if callable(close):
           close()
       if not cancelled:
           ...  # unchanged trailing/JSON answer push
   ```

   Closing the generator raises `GeneratorExit` inside the LangChain stream, which closes the underlying HTTP response for httpx-based clients. Confirm with the installed `langchain_openai` and `langchain_ollama` during implementation by watching the provider connection drop (Ollama logs show the request end).

4. In `_stream_chat_response`:

   ```python
   cancel_event = threading.Event()
   config = {"configurable": {"stream_queue": stream_queue, "token_queue": stream_queue, "cancel_event": cancel_event}}
   ...
   if await request.is_disconnected():
       cancel_event.set()
       logger.info("chat_stream_client_disconnected", streamed_chars=len(redactor.emitted))
       return
   ...
   except asyncio.CancelledError:
       cancel_event.set()
       raise
   finally:
       if not task.done():
           cancel_event.set()
   ```

   After the loop, `await task` raises `ChatCancelled` for a cancelled run. Catch it and return without an `error` frame.

5. Frontend: no change in this item. Stop already aborts the fetch, which the route sees as a disconnect within one 0.5 s poll.

**Tests (write first).**

| Test | Fails today because | AC |
| --- | --- | --- |
| `test_invoke_llm_streaming_stops_on_cancel_event` (`FakeStreamingLLM(endless=True)`, set event after 3 chunks from another thread) | Loop never checks; test times out at 2 s | AC3 |
| `test_invoke_llm_streaming_closes_provider_stream_on_cancel` (assert `llm.closed.is_set()`) | No close | AC3 |
| `test_safe_node_reraises_chat_cancelled` | Wrapper converts to `SAFE_ERROR_RESPONSE` | AC4 |
| `test_safe_node_skips_node_when_already_cancelled` | No pre-check | AC4 |
| `test_disconnect_sets_cancel_event_and_thread_exits` (fake graph loops until `cancel_event` is set, records exit in a `threading.Event`; `FakeRequest(disconnect_after_polls=2)`; assert exit within 2 s) | Event is never set | AC2, AC5 |
| `test_cancelled_turn_saves_no_messages` | Covered once cancel exists | AC7 |

Wrap time-bound assertions with `exited.wait(timeout=2.0)` so a regression fails instead of hanging.

**Verify.**

```bash
cd backend && pytest tests/test_chat_cancellation.py tests/test_chat_stream_lifecycle.py -v
```

Manual with Ollama (slow models make this visible): start a long answer, click Stop, and confirm `chat_run_cancelled` in backend logs within about a second, and the Ollama server log shows the request ending early.

**Edge cases.** Cancel during a non-streaming node (planner, verify): the current LLM call finishes, then the next `_safe_node` check stops the graph. Cancel after `STREAM_END`: no effect. Clarify fast path: nothing to cancel.

**Out of scope.** Interrupting non-streaming LLM calls mid-request. Explicit Stop endpoint (STREAM-008).

**Docs to update.** "Frontend streaming reference" in this file: Stop cancels backend generation. `docs/engineering/issues.md`: `asyncio.to_thread` cancellation does not stop threads.

---

## STREAM-004: Durable turns with terminal status

- Priority: `P1`
- Status: `done` (2026-12-18)
- Depends on: STREAM-002, STREAM-003
- Area: Chat persistence, sessions, incident memory
- Target files:
  - `backend/app/models/db.py` (`ChatMessageDB`, `_ensure_chat_message_columns`)
  - `backend/alembic/versions/0006_chat_message_run_status.py` (new)
  - `backend/app/api/chat_persistence.py` (new)
  - `backend/app/api/chat.py`
  - `backend/app/api/chat_session_ops.py`
  - `backend/app/api/sessions.py`
  - `backend/app/api/incident_memory.py`
  - `backend/app/ingestion/chat_ingest.py`
  - `backend/app/models/schemas.py` (`ChatRequest`, `ChatMessageOut`)
  - `frontend/src/types/index.ts`
  - `frontend/src/lib/chat-stream-client.ts`
  - `frontend/src/hooks/use-chat-stream.ts`
  - `frontend/src/components/chat/message-bubble.tsx`
  - `backend/tests/test_chat_persistence.py` (new)

**Problem.**

- Messages are saved only after a successful run (`chat.py:414-449`). Disconnect, Stop, or an error loses both the user question and the partial answer.
- Regenerate deletes the old assistant row and commits before streaming (`chat_session_ops.py:67-68`). Edit deletes later messages up front (`chat_session_ops.py:99-107`). An aborted or failed regenerate or edit destroys the previous answer.
- `ChatRequest.skip_user_message_save` is client-settable (`schemas.py:114`), so any client can drop the user message from history.
- There is no turn identity to correlate logs, retries, or a future resume.

**User story.** As an engineer, when I stop a long answer or my connection drops, the question and what I already read are still in the session, marked as stopped. Regenerating never loses the answer I already had.

**Acceptance criteria.**

- AC1: `chat_messages` gains `status VARCHAR(16) NOT NULL DEFAULT 'completed'` and `run_id VARCHAR(36) NULL` (indexed). Existing rows read as `completed`.
- AC2: With a `session_id`, the user message (unless server-derived skip) and an assistant placeholder (`status='streaming'`, empty content, new `run_id`) are committed before the graph starts.
- AC3: The first SSE frame is `run_started {run_id, user_message_id, assistant_message_id, user_created_at}`. Without a session, IDs are `null` and `run_id` is still present.
- AC4: The placeholder ends in exactly one terminal state:
  - `completed`: final redacted answer, citations, confidence, timings, trace (same fields as today).
  - `interrupted`: the redacted text already streamed (`redactor.emitted` plus flush), no citations, `confidence = null`.
  - `failed`: redacted streamed text (may be empty) and `agent_trace_json` containing `{"error_code": ...}`.
- AC5: `done` still includes `user_message_id`, `assistant_message_id`, timestamps, and `session` (persist before `done`).
- AC6: Regenerate keeps the old assistant row until the new one completes, then deletes it in the same transaction as finalizing. On `interrupted` or `failed`, the new placeholder is deleted and the old answer stays.
- AC7: Edit applies the content change and deletes later messages only when the new answer completes, in one transaction. On `interrupted` or `failed`, nothing changes except the placeholder is deleted.
- AC8: `skip_user_message_save` is derived on the server (true only for regenerate and edit). A client-supplied value is ignored.
- AC9: Assistant rows with `status != 'completed'` are excluded from: the chat history passed to the graph (`chat.py:686-715`), `_history_before` (`chat_session_ops.py`), the incident-memory draft (`incident_memory.py:337-358`), and chat ingestion (`chat_ingest.py:30-32`).
- AC10: `GET /api/sessions/{id}/messages` returns `status` and `run_id`. Rows still `streaming` and older than `CHAT_RUN_STALE_SECONDS` (default 900) are updated to `interrupted` and returned that way.
- AC11: Terminal writes use their own `SessionLocal()`, so they succeed after the request-scoped session has closed.
- AC12: Frontend: Stop and mid-stream errors keep the partial answer in the transcript with a "Stopped" or "Failed" label instead of dropping it.
- AC13: Tenant isolation: a user cannot finalize, read, or regenerate a message in another user's session (existing 404 behavior preserved).

**Contract changes.**

- New SSE event `run_started`.
- `ChatMessageOut` gains `status: Literal["streaming", "completed", "interrupted", "failed"] = "completed"` and `run_id: str | None = None`.
- `done` gains `run_id`.
- `ChatRequest.skip_user_message_save` is ignored and marked deprecated in the schema description. Remove it after one release.

**Implementation guide.**

1. Schema.
   - `ChatMessageDB`: add `status: Mapped[str] = mapped_column(String(16), default="completed", server_default="completed")` and `run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)`.
   - `_ensure_chat_message_columns`: add `ALTER TABLE chat_messages ADD COLUMN status VARCHAR(16) NOT NULL DEFAULT 'completed'` and `ALTER TABLE chat_messages ADD COLUMN run_id VARCHAR(36)`, plus `CREATE INDEX IF NOT EXISTS ix_chat_messages_run_id ON chat_messages (run_id)`.
   - Alembic `0006_chat_message_run_status.py`, mirroring `0005`, idempotent (check columns before adding, since `init_db()` runs first in production).

2. Create `chat_persistence.py` and move persistence out of `chat.py` (which is already 775 lines):

   ```python
   """Chat turn persistence: placeholder at start, one terminal write at the end."""

   from __future__ import annotations

   import json
   from dataclasses import dataclass
   from datetime import datetime

   from sqlalchemy import delete, select
   from sqlalchemy.orm import Session

   from app.models.db import ChatMessageDB, ChatSession, SessionLocal
   from app.timeutil import utc_now_naive

   TurnStatus = str  # "completed" | "interrupted" | "failed"


   @dataclass(frozen=True)
   class EditPlan:
       user_message_id: int
       new_content: str
       cutoff_created_at: datetime


   @dataclass(frozen=True)
   class TurnRecord:
       run_id: str
       session_id: int | None
       user_message_id: int | None
       assistant_message_id: int | None
       user_created_at: datetime | None
       replaces_message_id: int | None = None
       edit_plan: EditPlan | None = None


   def start_turn(db: Session, *, run_id: str, session_id: int, user_id: int, user_message: str,
                  parent_message_id: int | None, attachments_json: str | None, model_id: str | None,
                  skip_user_message_save: bool, replaces_message_id: int | None = None,
                  edit_plan: EditPlan | None = None) -> TurnRecord | None:
       session = db.scalar(select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user_id))
       if session is None:
           return None
       user_msg = None
       if not skip_user_message_save:
           user_msg = ChatMessageDB(session_id=session_id, role="user", content=user_message,
                                    parent_message_id=parent_message_id, attachments_json=attachments_json,
                                    run_id=run_id)
           db.add(user_msg)
       placeholder = ChatMessageDB(session_id=session_id, role="assistant", content="", status="streaming",
                                   parent_message_id=parent_message_id, model_id=model_id, run_id=run_id)
       db.add(placeholder)
       if session.title == "New Chat" and user_message:
           session.title = user_message[:50] + ("..." if len(user_message) > 50 else "")
       session.updated_at = utc_now_naive()
       db.commit()
       if user_msg is not None:
           db.refresh(user_msg)
       db.refresh(placeholder)
       return TurnRecord(run_id=run_id, session_id=session_id,
                         user_message_id=user_msg.id if user_msg else None,
                         assistant_message_id=placeholder.id,
                         user_created_at=user_msg.created_at if user_msg else None,
                         replaces_message_id=replaces_message_id, edit_plan=edit_plan)


   def finalize_turn(turn: TurnRecord, *, status: TurnStatus, content: str, citations_json: str | None = None,
                     confidence: float | None = None, node_timings_json: str | None = None,
                     agent_trace_json: str | None = None) -> dict | None:
       """Write the single terminal state. Returns done-payload persistence fields, or None if discarded."""
       if turn.assistant_message_id is None:
           return None
       db = SessionLocal()
       try:
           placeholder = db.get(ChatMessageDB, turn.assistant_message_id)
           if placeholder is None or placeholder.status != "streaming":
               return None
           replacing = turn.replaces_message_id is not None or turn.edit_plan is not None
           if status != "completed" and replacing:
               db.delete(placeholder)
               db.commit()
               return None
           placeholder.status = status
           placeholder.content = content
           placeholder.citations_json = citations_json
           placeholder.confidence = confidence
           placeholder.node_timings_json = node_timings_json
           placeholder.agent_trace_json = agent_trace_json
           if status == "completed" and turn.replaces_message_id is not None:
               old = db.get(ChatMessageDB, turn.replaces_message_id)
               if old is not None and old.session_id == placeholder.session_id:
                   db.delete(old)
           if status == "completed" and turn.edit_plan is not None:
               _apply_edit_plan(db, placeholder, turn.edit_plan)
           session = db.get(ChatSession, placeholder.session_id)
           session.updated_at = utc_now_naive()
           db.commit()
           db.refresh(placeholder)
           db.refresh(session)
           return {
               "user_message_id": turn.user_message_id,
               "assistant_message_id": placeholder.id,
               "user_created_at": turn.user_created_at,
               "assistant_created_at": placeholder.created_at,
               "session": {"id": session.id, "title": session.title, "updated_at": session.updated_at,
                           "is_resolved": session.is_resolved, "scope_mode": session.scope_mode or "scoped"},
           }
       except Exception:
           db.rollback()
           raise
       finally:
           db.close()


   def _apply_edit_plan(db: Session, placeholder: ChatMessageDB, plan: EditPlan) -> None:
       user_msg = db.get(ChatMessageDB, plan.user_message_id)
       if user_msg is None or user_msg.session_id != placeholder.session_id:
           return
       user_msg.content = plan.new_content
       db.execute(
           delete(ChatMessageDB).where(
               ChatMessageDB.session_id == placeholder.session_id,
               ChatMessageDB.parent_message_id.is_(None),
               ChatMessageDB.id.notin_([user_msg.id, placeholder.id]),
               ChatMessageDB.created_at >= plan.cutoff_created_at,
           )
       )
   ```

   Keep `_persistence_done_fields` in `chat.py`; it already serializes this dict shape.

3. `chat_session_ops.py`:
   - `_prepare_regenerate`: remove `db.delete(assistant)` and `db.commit()`. Return `(user_content, history, parent_id, replaces_message_id=assistant.id)`.
   - `_prepare_edit_branch`: remove the mutation, delete, and commit. Return `(new_content, history, parent_id, EditPlan(user_msg.id, new_content.strip(), user_msg.created_at))`.
   - `_ordered_messages` and `_history_before`: skip assistant rows whose `status != "completed"`.

4. `chat.py` `chat()`:
   - Derive `skip_user_save = bool(payload.regenerate_assistant_message_id or payload.edit_user_message_id)`. Never read `payload.skip_user_message_save`.
   - Filter history queries at lines 695-715 with `or_(ChatMessageDB.role == "user", ChatMessageDB.status == "completed")`.
   - Generate `run_id = str(uuid.uuid4())` and bind it into structlog context with `request_id`.

5. `_stream_chat_response` (and the clarify path):
   - When `payload.session_id`, call `start_turn(...)` before starting the graph thread. If it returns `None`, yield `SESSION_SAVE_FAILED` and return.
   - Yield `run_started` first.
   - Track a single `terminal_status` variable and finalize exactly once in `finally`:

   ```python
   turn: TurnRecord | None = ...
   terminal: dict | None = None   # set on the success path before yielding done
   outcome = "interrupted"
   error_code: str | None = None
   try:
       ...
       # success path:
       terminal = finalize_turn(turn, status="completed", content=safe_answer, ...) if turn else None
       if turn and terminal is None and not (turn.replaces_message_id or turn.edit_plan):
           yield _sse_error("SESSION_SAVE_FAILED", "Unable to save the completed chat session.")
           return
       outcome = "completed"
       if terminal:
           done_payload.update(_persistence_done_fields(terminal))
       yield format_sse("done", done_payload)
   finally:
       if turn and outcome != "completed":
           partial = redactor.emitted + redactor.flush()
           status = "failed" if error_code else "interrupted"
           trace = json.dumps({"error_code": error_code}) if error_code else None
           finalize_turn(turn, status=status, content=partial, agent_trace_json=trace)
   ```

   Set `error_code` wherever the route yields an `error` frame (`STREAM_FAILED`, `PIPELINE_ERROR`).
   - `finalize_turn` runs synchronous DB work inside an async generator's `finally`. On disconnect the generator is closed with `GeneratorExit` or `CancelledError`; a synchronous call there is safe. Do not `await` inside that `finally`.

6. `sessions.py`: map `status` and `run_id` in `_message_to_out`. Before returning a page, run:

   ```python
   cutoff = utc_now_naive() - timedelta(seconds=settings.chat_run_stale_seconds)
   db.execute(
       update(ChatMessageDB)
       .where(ChatMessageDB.session_id == session_id, ChatMessageDB.status == "streaming",
              ChatMessageDB.created_at < cutoff)
       .values(status="interrupted")
   )
   db.commit()
   ```

   Add `chat_run_stale_seconds: int = 900` to `config.py` and `CHAT_RUN_STALE_SECONDS` to `.env.example`.

7. `incident_memory.py` (both queries at 337 and 356) and `chat_ingest.py`: add `or_(ChatMessageDB.role == "user", ChatMessageDB.status == "completed")`.

8. Frontend:
   - Types: `export type MessageStatus = "streaming" | "completed" | "interrupted" | "failed";` add `status?: MessageStatus; run_id?: string | null;` to `ChatMessage`; add `run_started` to `StreamEvent`; add `run_id?: string` to `DonePayload`.
   - `chat-stream-client.ts`: `onRunStarted` callback and `case "run_started"`.
   - `use-chat-stream.ts`: keep a `runRef` with `{runId, userMessageId, assistantMessageId}`. In the `AbortError` branch and the `streamError` branch, if `fullAnswer.trim()` is non-empty, append the user message (unless `skipUserInHistory`) and an assistant message with `status: "interrupted"` or `"failed"`, `id: runRef.current.assistantMessageId`, `content: normalizeAssistantAnswer(fullAnswer)`. Then clear the live answer.
   - `message-bubble.tsx`: render a muted label for `interrupted` ("Stopped"), `failed` ("Failed"), and `streaming` ("Still generating. Reload to see the result." until STREAM-008).
   - Exclude non-completed assistant messages from the incident draft button visibility (`resolution-draft-modal.tsx` caller) if it reads messages client-side.

**Tests (write first).**

| Test | File | AC |
| --- | --- | --- |
| `test_placeholder_committed_before_graph_starts` (fake graph asserts a `streaming` row exists for its `run_id` inside `invoke`) | `test_chat_persistence.py` | AC2 |
| `test_first_frame_is_run_started_with_ids` | `test_chat_persistence.py` | AC3 |
| `test_completed_turn_matches_done_ids` | `test_chat_persistence.py` | AC4, AC5 |
| `test_disconnect_marks_interrupted_with_streamed_text` (`FakeRequest(disconnect_after_polls=…)`) | `test_chat_persistence.py` | AC4, AC11 |
| `test_pipeline_error_marks_failed_with_error_code` | `test_chat_persistence.py` | AC4 |
| `test_regenerate_failure_keeps_old_answer` | `test_chat_regenerate.py` | AC6 |
| `test_regenerate_success_replaces_old_answer` | `test_chat_regenerate.py` | AC6 |
| `test_edit_failure_keeps_original_branch` | `test_chat_regenerate.py` | AC7 |
| `test_client_skip_user_message_save_ignored` | `test_chat_persistence.py` | AC8 |
| `test_interrupted_assistant_excluded_from_next_turn_history` (assert graph `invoke_input["chat_history"]`) | `test_chat_persistence.py` | AC9 |
| `test_incident_draft_ignores_interrupted_answers` | `test_incident_memory*.py` | AC9 |
| `test_messages_page_marks_stale_streaming_interrupted` | `test_api_sessions.py` | AC10 |
| `test_cannot_regenerate_foreign_session_message` (existing 404 path still holds) | `test_chat_regenerate.py` | AC13 |
| `keeps partial answer as interrupted on stop` | `frontend/src/hooks/use-chat-stream.test.ts` | AC12 |

**Verify.**

```bash
cd backend && alembic upgrade head   # isolated dev DB on :5433
pytest tests/test_chat_persistence.py tests/test_chat_regenerate.py tests/test_api_sessions.py tests/test_api_chat.py -v
cd ../frontend && npm run test && npx playwright test e2e/app.spec.ts -g "stop"
```

Manual on :3100: ask a question, click Stop after a few lines, reload. The question and partial answer are there with "Stopped". Regenerate an answer, stop it mid-way, reload: the original answer is still there.

**Edge cases.** Two tabs regenerating the same message: the second finalize finds the old row already deleted and still completes. Session deleted mid-stream: `finalize_turn` finds no placeholder (cascade) and returns `None`; the route emits `SESSION_SAVE_FAILED`. Clarify path: uses `start_turn` + immediate `finalize_turn(status="completed")`.

**Out of scope.** Reattaching to an in-flight run (STREAM-008). Saving partial text periodically during streaming (only terminal writes here).

**Docs to update.** `docs/migrations.md` (0006 entry), `docs/API.md` "Chat" (`run_started`, message `status`), `.env.example` (`CHAT_RUN_STALE_SECONDS`), `.cursor/rules/chat-streaming-workflow.mdc` (placeholder-then-terminal rule).

---

## STREAM-005: Heartbeat and proxy-safe SSE headers

- Priority: `P1`
- Status: `done` (2026-12-18)
- Depends on: STREAM-001
- Area: Chat API, OpenAI-compatible API
- Target files:
  - `backend/app/api/chat.py`
  - `backend/app/api/openai_compat.py`
  - `backend/app/agents/stream_events.py`
  - `backend/app/config.py`
  - `frontend/src/lib/chat-stream-client.test.ts`
  - `backend/tests/test_chat_stream_lifecycle.py`

**Problem.** During long synthesis with local models (60 s or more before the first token), the stream sends nothing. Reverse proxies and load balancers with idle timeouts (commonly 60 s) cut the connection. The real endpoint sets no `Cache-Control` or `X-Accel-Buffering`; only the e2e mock does (`frontend/e2e/fixtures/mock-chat-sse.ts:28`).

**Acceptance criteria.**

- AC1: When no frame has been sent for `CHAT_SSE_HEARTBEAT_SECONDS` (default 15), the route sends the SSE comment `: ping\n\n`.
- AC2: All chat `StreamingResponse`s (`chat.py` main and clarify, `openai_compat.py` streaming) send `Cache-Control: no-cache, no-transform` and `X-Accel-Buffering: no`.
- AC3: The frontend parser ignores comment frames without warnings.
- AC4: `/v1/chat/completions` forwards ping comments unchanged.
- AC5: No heartbeat is sent once the stream has ended.

**Implementation guide.**

1. `stream_events.py`:

   ```python
   SSE_HEADERS = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
   SSE_PING = b": ping\n\n"
   ```

2. `config.py`: `chat_sse_heartbeat_seconds: float = 15.0`.

3. In the read loop, track `last_sent = time.monotonic()` and update it at every `yield`. In the `queue.Empty` branch:

   ```python
   except queue.Empty:
       if time.monotonic() - last_sent >= settings.chat_sse_heartbeat_seconds:
           last_sent = time.monotonic()
           yield SSE_PING
       continue
   ```

   Keeping the update in one place is easier with a small inner helper `def _sent(frame: bytes) -> bytes` that sets `last_sent` and returns the frame.

4. Pass `headers=SSE_HEADERS` to both `StreamingResponse`s in `chat.py`, and `headers={**SSE_HEADERS, "X-Contexto-Completion-Id": completion_id}` in `openai_compat.py`.

5. In `_adapt_contexto_sse_to_openai`, before the `data:` check: `if line.startswith(":"): yield part + b"\n\n"; continue`.

6. Frontend parser already skips chunks without a `data: ` line (`chat-stream-client.ts:64-65`). Add a test that locks this in.

**Tests (write first).**

| Test | Fails today because | AC |
| --- | --- | --- |
| `test_heartbeat_sent_during_silent_synthesis` (settings override 0.2 s, fake graph sleeps 0.7 s before first token; expect at least two `comment == "ping"` frames) | No pings | AC1 |
| `test_chat_response_sse_headers` (`client.post("/api/chat")` then assert headers) | Headers missing | AC2 |
| `test_v1_stream_forwards_ping` | Adapter drops comments | AC4 |
| `test_v1_stream_sse_headers` | Headers missing | AC2 |
| `ignores comment frames` (`processSseBuffer(": ping\n\ndata: {...}\n\n")` dispatches one event, no `onParseWarning`) | Locks current behavior | AC3 |

**Verify.**

```bash
cd backend && pytest tests/test_chat_stream_lifecycle.py tests/test_openai_compat.py -v -k "heartbeat or header or ping"
curl -N -s -D - -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"message":"Why did checkout retries spike?","tenant_id":1}' http://127.0.0.1:8100/api/chat | head -40
```

Expect the two headers and `: ping` lines during the silent phase with a slow Ollama model.

**Out of scope.** WebSocket transport.

**Docs to update.** `docs/engineering/issues.md` "Troubleshooting quick reference", "Chat is empty, stuck or slow" (pings and headers), `.env.example` (`CHAT_SSE_HEARTBEAT_SECONDS`).

---

## STREAM-006: Typed provider errors, timeouts, and retry

- Priority: `P1`
- Status: `done` (2026-12-18)
- Depends on: STREAM-001 (retry button needs STREAM-004)
- Area: LLM factory, chat API, frontend errors
- Target files:
  - `backend/app/llm/errors.py` (new)
  - `backend/app/llm/factory.py`
  - `backend/app/config.py`
  - `backend/app/agents/graph.py`
  - `backend/app/agents/state.py`
  - `backend/app/api/chat.py`
  - `frontend/src/lib/chat-stream-client.ts`
  - `frontend/src/hooks/use-chat-stream.ts`
  - `frontend/src/components/chat/live-assistant-bubble.tsx`
  - `backend/tests/test_llm_errors.py` (new)

**Problem.** Every failure becomes "Something went wrong" (`chat.py:325-328`, `chat.py:378-380`). Quota, auth, rate limit, timeout, and provider-down failures look the same, so users cannot tell whether to retry or call an admin. LLM clients are built without explicit timeouts or retry counts (`factory.py:67-137`).

**Acceptance criteria.**

- AC1: `classify_llm_error(exc)` maps exceptions to one of: `PROVIDER_QUOTA`, `PROVIDER_AUTH`, `PROVIDER_RATE_LIMITED`, `PROVIDER_TIMEOUT`, `PROVIDER_UNAVAILABLE`, `PROVIDER_MODEL_UNAVAILABLE`, `PIPELINE_ERROR`, each with `retryable` and a fixed user message.
- AC2: The `error` SSE payload gains `retryable: boolean`. `code` uses the classified value. `message` never contains exception text, URLs, or keys.
- AC3: `_safe_node` stores the classification in `state["error_detail"]`. The route uses it for `PIPELINE_ERROR` cases.
- AC4: Every chat provider in the factory receives `LLM_REQUEST_TIMEOUT_SECONDS` (default 120) and, where supported, `LLM_MAX_RETRIES` (default 2).
- AC5: The frontend shows the message per code, and a Retry button when `retryable` is true. Retry calls regenerate on the failed placeholder (`run_started.assistant_message_id`), so no duplicate user message is created.
- AC6: Logs keep the raw exception (`exc_info=True`) for operators.

**Implementation guide.**

1. `errors.py`, matching by class name and status so no provider SDK import is needed:

   ```python
   """Map provider exceptions to stable, user-safe chat error codes."""

   from __future__ import annotations

   from dataclasses import asdict, dataclass


   @dataclass(frozen=True)
   class ProviderErrorInfo:
       code: str
       retryable: bool
       message: str

       def as_dict(self) -> dict:
           return asdict(self)


   QUOTA = ProviderErrorInfo("PROVIDER_QUOTA", False, "The model provider account is out of quota. Ask an admin to check billing.")
   AUTH = ProviderErrorInfo("PROVIDER_AUTH", False, "The model provider rejected Contexto's credentials. Ask an admin to check the API key.")
   RATE = ProviderErrorInfo("PROVIDER_RATE_LIMITED", True, "The model provider is rate limiting requests. Try again shortly.")
   TIMEOUT = ProviderErrorInfo("PROVIDER_TIMEOUT", True, "The model took too long to respond. Try again or pick a smaller model.")
   UNAVAILABLE = ProviderErrorInfo("PROVIDER_UNAVAILABLE", True, "The model provider is unreachable. Try again shortly.")
   MODEL = ProviderErrorInfo("PROVIDER_MODEL_UNAVAILABLE", False, "The selected model is not available. Pick another model.")
   GENERIC = ProviderErrorInfo("PIPELINE_ERROR", True, "Something went wrong while processing your question.")


   def _status(exc: BaseException) -> int | None:
       status = getattr(exc, "status_code", None)
       if status is None:
           status = getattr(getattr(exc, "response", None), "status_code", None)
       return status if isinstance(status, int) else None


   def _aws_code(exc: BaseException) -> str | None:
       response = getattr(exc, "response", None)
       if isinstance(response, dict):
           return (response.get("Error") or {}).get("Code")
       return None


   def classify_llm_error(exc: BaseException) -> ProviderErrorInfo:
       name = type(exc).__name__
       status = _status(exc)
       text = str(exc).lower()
       aws = _aws_code(exc)
       if "insufficient_quota" in text or "quota" in (aws or "").lower():
           return QUOTA
       if name in {"AuthenticationError", "PermissionDeniedError"} or status in (401, 403) or aws in {"AccessDeniedException", "UnrecognizedClientException"}:
           return AUTH
       if name == "RateLimitError" or status == 429 or aws == "ThrottlingException":
           return RATE
       if "timeout" in name.lower() or status in (408, 504):
           return TIMEOUT
       if status == 404 or name == "NotFoundError" or ("model" in text and "not found" in text):
           return MODEL
       if name in {"APIConnectionError", "ConnectError", "ConnectionError", "ServiceUnavailableError"} or status in (502, 503):
           return UNAVAILABLE
       return GENERIC
   ```

2. `state.py`: add `error_detail: dict | None`. `graph.py` `_safe_node` `except Exception`: `state["error_detail"] = classify_llm_error(exc).as_dict()`.

3. `chat.py`:
   - `_sse_error(code, message, retryable=True)` adds `retryable` to the payload.
   - `error_node` branch: `detail = result.get("error_detail") or GENERIC.as_dict()` and yield `_sse_error(detail["code"], detail["message"], detail["retryable"])`.
   - Task exception branch: `info = classify_llm_error(exc)` and yield that.

4. `config.py`: `llm_request_timeout_seconds: float = 120.0`, `llm_max_retries: int = 2`. `factory.py`, per provider (field names confirmed against the installed packages on 2026-12-14):

   | Provider class | Arguments |
   | --- | --- |
   | `ChatOpenAI`, `AzureChatOpenAI`, generic OpenAI | `timeout=…, max_retries=…` (`timeout` is the alias of `request_timeout`) |
   | `ChatOllama` | `client_kwargs={"timeout": …}` (no retry option) |
   | `ChatAnthropic` | `default_request_timeout=…, max_retries=…` |
   | `ChatGroq` | `request_timeout=…, max_retries=…` |
   | `ChatGoogleGenerativeAI` | `timeout=…, max_retries=…` |
   | `ChatBedrockConverse` | `config=botocore.config.Config(read_timeout=int(…), retries={"max_attempts": max_retries + 1, "mode": "standard"})` |

   For streaming, httpx-based clients apply the timeout per read, so a long first-token wait on a large local model can hit it. Document raising `LLM_REQUEST_TIMEOUT_SECONDS` for models like `qwen3.5` on CPU.

5. Frontend: extend `ErrorPayload` with `retryable?: boolean`. Store `{message, code, retryable}` in the stream store. In `live-assistant-bubble.tsx`, render a Retry button when `retryable` and a failed placeholder ID exists; it calls `sendMessage({... regenerateAssistantMessageId: failedId })`.

**Tests (write first).**

| Test | AC |
| --- | --- |
| `test_classify_openai_insufficient_quota` (fake class named `RateLimitError` with message containing `insufficient_quota`) | AC1 |
| `test_classify_auth_by_status`, `test_classify_rate_limit`, `test_classify_timeout_by_name`, `test_classify_bedrock_throttling`, `test_classify_unknown_is_generic` | AC1 |
| `test_pipeline_error_uses_classified_code_and_retryable` (fake node raises a `RateLimitError`-named exception) | AC2, AC3 |
| `test_error_message_never_contains_exception_text` (exception text contains `sk-secret`) | AC2 |
| `test_factory_passes_timeout_and_retries[openai, ollama, anthropic, groq, gemini]` (patch the class, assert kwargs) | AC4 |
| `renders retry for retryable errors` (frontend component test) | AC5 |

**Verify.**

```bash
cd backend && pytest tests/test_llm_errors.py tests/test_api_chat.py tests/test_llm_factory*.py -v
```

Manual: set `OPENAI_API_KEY=sk-invalid` with `LLM_PROVIDER=openai` on :8100, ask a question, and confirm the error reads as `PROVIDER_AUTH` with no Retry button. Stop Ollama with `LLM_PROVIDER=ollama` and confirm `PROVIDER_UNAVAILABLE` with Retry.

**Out of scope.** Automatic retry or provider fallback inside the graph.

**Docs to update.** `.env.example` (`LLM_REQUEST_TIMEOUT_SECONDS`, `LLM_MAX_RETRIES`), `docs/API.md` "Chat" `error` codes, `docs/engineering/issues.md` troubleshooting.

---

## STREAM-007: OpenAI-compatible adapter errors and final-answer mode

- Priority: `P2`
- Status: `done` (2026-12-18)
- Depends on: STREAM-001
- Area: `/v1/chat/completions`, CLI, MCP
- Target files:
  - `backend/app/api/openai_compat.py`
  - `backend/app/config.py`
  - `backend/tests/test_openai_compat.py`

**Problem.**

- The streaming adapter raises `HTTPException` when it sees an `error` frame (`openai_compat.py:115-119`). Headers are already sent, so clients see a dropped connection instead of an error.
- The non-streaming path concatenates `token` text (`openai_compat.py:196-215`). After STREAM-001 that text includes every verify pass, and it ignores `done.answer`, which is the verified, redacted answer.
- OpenAI clients cannot retract streamed text, so `answer_reset` has no direct mapping.

**Acceptance criteria.**

- AC1: Streaming: an `error` frame becomes `data: {"error": {"message": ..., "type": "contexto_error", "code": ...}}` followed by `data: [DONE]`. The HTTP status stays 200 (headers are already sent).
- AC2: Non-streaming: returns `done.answer` as the message content. An `error` frame returns HTTP 502 with `{"error": {"code", "message"}}`.
- AC3: New setting `CHAT_V1_STREAM_MODE`:
  - `final` (default): the adapter buffers internal tokens and streams `done.answer` in chunks after `done`. Output always equals the verified, cited answer.
  - `live`: streams tokens as they arrive. On `answer_reset` it emits a chunk `"\n\n[Revised after verification]\n\n"`.
- AC4: Citations still go out in the `: contexto-meta` comment.

**Implementation guide.**

1. `config.py`: `chat_v1_stream_mode: Literal["final", "live"] = "final"`.
2. In `_adapt_contexto_sse_to_openai`, accept `mode`. For `final`, ignore `token` frames and on `done` split `payload["answer"]` into chunks of about 40 characters at whitespace and yield each as `_openai_chunk`. For `live`, keep current token behavior and map `answer_reset` to the separator chunk.
3. Replace the `raise HTTPException` with the error chunk, `[DONE]`, and `return`.
4. Non-streaming: read the `done` payload's `answer`; on `error`, return `JSONResponse(status_code=502, content={"error": {...}})`.

**Tests (write first).** `test_v1_stream_error_becomes_error_chunk`, `test_v1_nonstream_uses_done_answer`, `test_v1_nonstream_error_returns_502`, `test_v1_stream_final_mode_streams_done_answer_only`, `test_v1_stream_live_mode_marks_answer_reset`.

**Verify.**

```bash
cd backend && pytest tests/test_openai_compat.py -v
cd ../cli && contexto ask "why did retries spike?"   # against :8100 with a ctxo_ key
```

**Tradeoff.** `final` mode delays the first visible token for `/v1` clients until synthesis and verify finish. It keeps the external API's output identical to the saved, cited answer. Teams that prefer latency can set `live`.

**Docs to update.** `docs/CLI.md`, `AGENTS.md` `/v1/chat/completions` notes, `.env.example`.

---

## STREAM-008: Run IDs, sequenced events, and resume

- Priority: `P2`
- Status: `done` (2026-12-18)
- Depends on: STREAM-004, STREAM-005
- Split: implement as 008a (backend event log, sequence IDs, reattach and cancel endpoints) and 008b (frontend reattach, backoff, multi-tab).
- Area: Chat runtime, Redis, frontend stream client
- Target files:
  - `backend/app/chat_runs/__init__.py`, `event_log.py`, `manager.py`, `runner.py` (new)
  - `backend/app/api/chat.py`
  - `backend/app/api/chat_runs.py` (new router) and `backend/app/main.py`
  - `backend/app/config.py`
  - `frontend/src/lib/chat-stream-client.ts`
  - `frontend/src/hooks/use-chat-stream.ts`
  - `frontend/src/components/chat/chat-interface.tsx`
  - `backend/tests/test_chat_runs.py` (new), `frontend/e2e/chat-resume.spec.ts` (new)

**Problem.** The run lives inside one HTTP response. A reload, network drop, or second tab cannot see an in-flight answer. t3code solves this with a server-owned run, sequence numbers on every frame, and a subscribe call that replays from a cursor then tails live. Contexto needs the same model at a smaller scale.

**Design decisions.**

- The run is decoupled from the response. `POST /api/chat` starts a producer task and returns a response that tails the run's event log from sequence 0. Reattach uses the same tail code.
- Event log interface with two backends: Redis Streams (default when `USE_CELERY=true`, since Redis is already a readiness dependency) and an in-memory log (single process, tests, `USE_CELERY=false`).
- Redis stream IDs are explicit `0-<seq>`, so the SSE `id:` maps directly to the stream ID and `XRANGE key (0-<after> +` replays.
- Disconnect no longer cancels immediately. Each tailing response refreshes `chat:run:{run_id}:seen` every 10 s (TTL 60 s). The producer cancels with reason `disconnect_timeout` when no subscriber has been seen for `CHAT_DISCONNECT_GRACE_SECONDS` (default 30). Explicit Stop calls the cancel endpoint and cancels at once.
- Cancel works across workers through `chat:run:{run_id}:cancel` (SET with TTL), polled by the producer each loop. The in-memory backend uses the `threading.Event` from STREAM-003.

**Acceptance criteria.**

- AC1: Every frame of a run carries `id: <seq>`, starting at 1 and strictly increasing. `run_started` is seq 1.
- AC2: `GET /api/chat/runs/{run_id}/events?after=<seq>` replays frames with `seq > after`, then tails live until a terminal frame (`done`, `error`, or `run_interrupted`). `Last-Event-ID` is used when `after` is absent.
- AC3: `POST /api/chat/runs/{run_id}/cancel` returns 202, is idempotent, and leads to `run_interrupted {reason: "user_cancelled"}` and an `interrupted` message row.
- AC4: Both endpoints require the caller to own the session of the run's assistant message and re-check tenant access for scoped sessions. Unknown or foreign runs return 404.
- AC5: If the log has expired and the message is terminal, reattach returns a synthesized `snapshot {content, status, citations}` frame plus the terminal frame from the DB row.
- AC6: If the message is `streaming` but no producer is alive (log idle longer than `CHAT_RUN_STALE_SECONDS`), reattach marks it `interrupted` and returns `run_interrupted {reason: "server_restart"}`.
- AC7: Closing the tab for less than the grace period and reopening resumes the same run without cancelling it.
- AC8: Frontend: on page load, if the latest assistant message is `streaming` with a `run_id`, the client reattaches with `after=0` and streams into the live bubble.
- AC9: Frontend: on a network error (not `AbortError`), the client reattaches with `after=<last seq>` and backoff of 1, 2, then 4 seconds, up to 3 attempts. Frames with `seq <= last seq` are dropped.
- AC10: Frontend: Stop calls the cancel endpoint, then aborts the fetch.
- AC11: A second tab on the same session sees the live run through reattach.
- AC12: Redis log keys expire `CHAT_RUN_LOG_TTL_SECONDS` (default 3600) after the terminal frame. Streams are capped with `MAXLEN ~ 10000`.

**Contract changes.**

- SSE `id:` line on every frame.
- New events: `run_interrupted {reason: "user_cancelled" | "disconnect_timeout" | "server_restart"}`, `snapshot {content, status, citations}`.
- New endpoints listed in AC2 and AC3.

**Implementation guide.**

1. `event_log.py`:

   ```python
   class RunEventLog(Protocol):
       async def append(self, run_id: str, frame_type: str, payload: dict) -> int: ...
       async def read_after(self, run_id: str, after: int) -> list[tuple[int, str, dict]]: ...
       async def tail(self, run_id: str, after: int, block_ms: int) -> list[tuple[int, str, dict]]: ...
       async def mark_terminal(self, run_id: str) -> None: ...
       async def request_cancel(self, run_id: str) -> None: ...
       async def cancel_requested(self, run_id: str) -> bool: ...
       async def touch_subscriber(self, run_id: str) -> None: ...
       async def last_subscriber_seen(self, run_id: str) -> float | None: ...
   ```

   - `RedisRunEventLog` with `redis.asyncio`: `XADD chat:run:{id} 0-{seq} * ...` with `MAXLEN ~ 10000`, `XRANGE` for replay, `XREAD BLOCK block_ms` for tail, `EXPIRE` on terminal. Keep the next seq in `INCR chat:run:{id}:seq`.
   - `InMemoryRunEventLog`: `dict[str, list]` plus an `asyncio.Condition` per run.
   - Factory `get_run_event_log()` picks by `settings.use_celery`.

2. `runner.py`: move the body of `_stream_chat_response` into `async def run_chat_turn(..., log: RunEventLog, run_id: str)`. Replace each `yield format_sse(t, p)` with `await log.append(run_id, t, p)`. Replace `request.is_disconnected()` with the grace check on `last_subscriber_seen` and `cancel_requested`. Use `SessionLocal()` for DB access, since the request session closes when the response ends.

3. `manager.py`: a process-level registry `dict[run_id, asyncio.Task]` that keeps strong references, removes tasks on completion, and logs exceptions. `start(run_id, coro)`.

4. Response side: `async def tail_run(log, run_id, after)` yields `id: {seq}\ndata: {...}\n\n` frames, calls `touch_subscriber` every 10 s, sends `SSE_PING` when `tail` returns empty, and stops after a terminal frame.

5. `POST /api/chat`: validate as today, `start_turn` (STREAM-004), `manager.start(run_id, run_chat_turn(...))`, return `StreamingResponse(tail_run(log, run_id, 0), headers=SSE_HEADERS)`.

6. `chat_runs.py` router: the GET reattach and POST cancel endpoints. Authorize through `ChatMessageDB.run_id` (role assistant) joined to `ChatSession.user_id == current_user["id"]`, then `enforce_tenant_access(session.tenant_id, ...)` for scoped sessions.

7. Frontend (008b):
   - `processSseBuffer` reads the `id:` line and calls `onEventId(Number(id))` before dispatch.
   - `use-chat-stream.ts` keeps `lastSeqRef`, drops frames with `seq <= lastSeqRef.current`, and adds `reattach(runId, after)`, which reuses `readChatSseStream` against the GET endpoint.
   - Network error branch: backoff loop calling `reattach`.
   - `chat-interface.tsx`: after history loads, reattach when the last assistant message is `streaming`.
   - Stop: `apiFetch(POST /api/chat/runs/{id}/cancel)` then `abort()`.

**Tests (write first).**

| Test | AC |
| --- | --- |
| `test_frames_have_increasing_ids_starting_at_run_started` | AC1 |
| `test_reattach_replays_after_cursor_then_tails` (in-memory log, producer paused with an `asyncio.Event`) | AC2 |
| `test_reattach_uses_last_event_id_header` | AC2 |
| `test_cancel_endpoint_interrupts_run_and_marks_row` | AC3 |
| `test_reattach_foreign_run_404`, `test_cancel_foreign_run_404`, `test_reattach_after_tenant_removed_404` | AC4 |
| `test_reattach_expired_log_terminal_row_returns_snapshot` | AC5 |
| `test_reattach_orphaned_streaming_row_returns_server_restart` | AC6 |
| `test_disconnect_within_grace_does_not_cancel` and `test_disconnect_past_grace_cancels` (grace overridden to 0.3 s) | AC7 |
| `test_redis_log_roundtrip` (marked `@pytest.mark.redis`, skipped without Redis) | AC12 |
| Vitest: `drops duplicate seq`, `reattaches with backoff on network error` | AC9 |
| Playwright `chat-resume.spec.ts`: start a slow mocked run, reload mid-stream, assert text continues and ends with the same final answer; second page sees the run | AC8, AC11 |

**Verify.**

```bash
cd backend && pytest tests/test_chat_runs.py -v
docker compose -f docker-compose.dev.yml up -d redis && pytest tests/test_chat_runs.py -v -m redis
cd ../frontend && npm run test && npx playwright test e2e/chat-resume.spec.ts
```

Manual on :3100 with a slow Ollama model: start an answer, reload, and watch it continue. Open the same session in a second tab and watch it stream there too. Click Stop and confirm both tabs end with "Stopped".

**Edge cases.** Producer crash: the task registry logs the exception and the runner's `finally` writes `failed`. Process restart mid-run: AC6. Redis down: readiness already fails closed with `USE_CELERY=true`. With `USE_CELERY=false`, the in-memory log applies and multi-worker resume is unsupported (documented).

**Out of scope.** Full event sourcing, WebSocket transport, cross-region replay.

**Docs to update.** New ADR under `docs/architecture/` for "chat run decoupled from HTTP response" (use `/adr-new`), `docs/API.md` "Chat", "Frontend streaming reference" in this file, `.env.example` (`CHAT_DISCONNECT_GRACE_SECONDS`, `CHAT_RUN_LOG_TTL_SECONDS`).

---

## STREAM-009: Server-side token coalescing

- Priority: `P2`
- Status: `done` (2026-12-18)
- Depends on: STREAM-001
- Area: Chat API performance
- Target files: `backend/app/api/chat.py`, `backend/tests/test_chat_stream_lifecycle.py`

**Problem.** Each LLM chunk becomes one SSE frame and one `asyncio.to_thread(queue.get)` hop (`chat.py:318`, `chat.py:366`). Fast providers produce hundreds of tiny frames. The browser rAF flush hides most of the render cost, but frame count, JSON overhead, and thread hops grow with answer length, and `/v1` clients receive every fragment.

**Acceptance criteria.**

- AC1: After reading one token, the route drains further queued tokens without blocking and sends them as one `token` frame.
- AC2: A non-token item met while draining is processed in order right after the merged token frame.
- AC3: First-token latency does not increase (no timed wait).
- AC4: Merged frames are capped at 2,048 characters; larger backlogs split into several frames.

**Implementation guide.** Keep a `pending_item` variable. After a token arrives, loop on `stream_queue.get_nowait()` while the item is a `str` and the merged length is under the cap. Store the first non-token item in `pending_item` and process it on the next loop pass before calling `get` again. Run the merged text through the `StreamRedactor` once.

**Tests (write first).** `test_backlogged_tokens_merge_into_one_frame` (fake graph enqueues 50 tokens before the route reads), `test_merge_preserves_order_with_agent_step_between_tokens`, `test_merge_respects_cap`.

**Verify.** `pytest tests/test_chat_stream_lifecycle.py -v -k merge`, plus `frontend/e2e/chat-perf.spec.ts` budgets still pass.

**Out of scope.** A bounded queue with backpressure. Answers are short and STREAM-003 stops producers on disconnect, so an unbounded queue is acceptable for now.

---

## STREAM-010: Frontend history reconciliation

- Priority: `P2`
- Status: `done` (2026-12-18)
- Depends on: STREAM-004
- Area: Frontend chat state
- Target files:
  - `frontend/src/hooks/use-chat-stream.ts`
  - `frontend/src/hooks/use-chat-session-store.ts`
  - `frontend/src/components/chat/chat-interface.tsx`
  - `frontend/src/lib/incremental-markdown.ts` / `streaming-text.tsx`

**Problem.**

- The duplicate check skips an append only when the last message is an assistant message with identical content (`use-chat-stream.ts:279-285`). Two identical answers in a row are dropped, and a replayed `done` with different whitespace is duplicated.
- `applyDoneSessionUpdate` changes `currentSession.messages`, which re-runs the effect at `chat-interface.tsx:84-106`. That effect calls `loadHistory` and resets stream fields after every answer, undoing the optimistic append the streaming rules require.
- Completed markdown blocks are keyed by array index in `StreamingText`, so a block split change remounts the following blocks.

**Acceptance criteria.**

- AC1: Appends skip messages whose `id` already exists in history. Messages without an ID fall back to the current content check.
- AC2: The session store exposes `hydrationVersion`, bumped on session switch, older-page load, and explicit refresh, and not bumped by `applyDoneSessionUpdate`. The transcript hydration effect depends on `currentSession?.id` and `hydrationVersion`.
- AC3: After `done`, `loadHistory` is not called.
- AC4: Streaming markdown block keys are derived from block start offset, so completed blocks keep identity as the tail grows.
- AC5: The saved assistant message shows "Revised after streaming" when `done.answer_revised` is true (moved from STREAM-001). The flag also fires for redaction and cleanup, not only verify retries, so the note does not name verification. Persist the flag in `agent_trace_json` so reloaded history keeps it.

**Tests (write first).** `use-chat-session-store.test.ts`: `applyDoneSessionUpdate does not bump hydrationVersion`, `loadOlderMessages bumps hydrationVersion`. `use-chat-stream.test.ts`: `dedups by id`, `keeps two identical answers with different ids`. A `chat-interface` test with a `loadHistory` spy: `not called after done`. `incremental-markdown.test.ts`: `block keys stable as tail grows`.

**Verify.** `cd frontend && npm run test && npx playwright test e2e/chat-perf.spec.ts`.

**Out of scope.** Replacing the custom transcript windowing.

---

## STREAM-011: Recorded stream fixtures

- Priority: `P3`
- Status: `done` (2026-12-18)
- Depends on: STREAM-001
- Area: Test infrastructure
- Target files:
  - `backend/tests/fixtures/llm_streams/*.ndjson` (new)
  - `backend/scripts/record_llm_stream.py` (new)
  - `backend/tests/streaming_helpers.py`
  - `backend/tests/test_stream_fixtures.py` (new)

**Problem.** Streaming tests use hand-written chunk lists. Real providers split text differently (Ollama `qwen3.5` JSON wrappers, `llama3.2` evidence echo, OpenAI delimiter splits). t3code keeps NDJSON transcripts recorded from real providers and replays them through the real orchestrator. Contexto has no equivalent, so provider-specific regressions reach users first.

**Acceptance criteria.**

- AC1: `record_llm_stream.py --provider ollama --model llama3.2:1b --prompt-file <file> --out <name>.ndjson` records `{"t": "chunk", "text": ..., "ms": <since start>}` lines from a real `.stream()` call using the synthesis streaming prompt.
- AC2: `FakeStreamingLLM.from_fixture(path, speed=0)` replays a fixture.
- AC3: At least these fixtures exist and pass through `_invoke_llm_streaming` plus `_parse_streaming_response` with asserted visible text and parsed citations: `openai_delimited`, `ollama_qwen_json_wrapper`, `ollama_llama_evidence_echo`, `truncated_delimiter`, `pii_split_across_chunks`.
- AC4: Fixtures contain no real customer data; recordings use the ShopMax sample corpus.

**Verify.** `cd backend && pytest tests/test_stream_fixtures.py -v`.

---

## Verification matrix

Run this after any item that changes the stream, in addition to item-specific checks.

| Check | Command | Covers |
| --- | --- | --- |
| Backend streaming suite | `cd backend && pytest tests/test_api_chat.py tests/test_synthesis_streaming.py tests/test_chat_stream_lifecycle.py tests/test_openai_compat.py tests/test_generic_chat.py -v` | Contract, generic chat, `/v1` |
| Frontend unit | `cd frontend && npm run test` | Parser, stores, scheduler |
| Frontend e2e | `cd frontend && npx playwright test e2e/chat-perf.spec.ts e2e/app.spec.ts` | Budgets, Stop |
| ShopMax end to end | `cd backend && python scripts/e2e_org_scenario.py --skip-ingest --fast --tenant-id <id> --project-id <id>` | Grounded answers still cited |
| MSP isolation | `cd backend && python scripts/e2e_enterprise_msp.py --base-url http://127.0.0.1:8100 --fast` | Tenant isolation unchanged |
| Lints | `ReadLints` on touched files | Style |

## Frontend streaming reference

Moved from `AGENTS.md` on 2026-12-15. Rules for changing these files live in `.cursor/rules/chat-streaming-workflow.mdc`.

| File | Role |
| --- | --- |
| `frontend/src/hooks/use-chat-stream.ts` | Scoped stream stores, rAF flush scheduler, AbortController stop, perf marks |
| `frontend/src/stores/chat-stream-store.ts` | `main` / `thread` stream state |
| `frontend/src/lib/chat-stream-client.ts` | Shared SSE parser |
| `frontend/src/lib/incremental-markdown.ts` | Finalized blocks plus live plain-text tail |
| `frontend/src/components/chat/chat-interface.tsx` | Shell and composer; live bubble isolated |
| `frontend/src/components/chat/live-assistant-bubble.tsx` | Stream-only subscription |
| `frontend/src/components/chat/chat-transcript.tsx` | Windowed transcript (at most 80 mounted rows) and load-older |
| `frontend/src/hooks/use-pinned-scroll.ts` | rAF-coalesced pinned scroll |
| `frontend/performance-budgets.json` | CI and lab budgets |

Patterns:

- Transcript and composer do not subscribe to per-token `answer`.
- Tokens, citations, status and agent steps coalesce into at most one commit per frame.
- Completed markdown blocks are memoized; the unfinished tail renders as plain text. `normalizeAssistantAnswer` runs at `done` and on history only.
- Pinned scroll uses IntersectionObserver / near-bottom detection, coalesces `scrollTop` writes, and never smooth-scrolls while streaming.
- `done` message IDs drive optimistic append; no full-session refresh on send. Scrolling up loads older pages via cursor pagination.
- Tenants, projects and models load once through a shared bootstrap cache; tenant/project persist in `sessionStorage`.
- `window.__CONTEXTO_CHAT_PERF__.snapshot()` reports send, first token, first paint and done.

Lab budgets: first-token to paint p95 under 50ms, stream commit p95 under 8ms, composer interaction under 100ms, no long task over 50ms, at most 80 mounted rows, dashboard JS under 200KB gzip, CLS under 0.05. Field INP p75 needs production samples.

## Not adopted from t3code

- Full event sourcing with projections, outbox, and command receipts. A run log plus terminal message status covers Contexto's needs.
- Five coalescing layers and per-subscriber byte budgets. Answers are short; STREAM-009 covers frame overhead.
- WebSocket RPC with acknowledgement windows. SSE over `fetch` with `id:` and reattach is enough.
- Approvals, steering, queued messages, and git checkpoints. These belong to coding agents, which ADR-0001 keeps out of scope.

## Progress log

- 2026-12-14: Backlog created from the t3code comparison. All items `todo`. Evidence line numbers refer to the working tree on this date.
- 2026-12-15: STREAM-001 `done`. Backend: `STREAM_END` + `_invoke_graph_to_queue` (`chat.py`), `emit_answer_reset` / `is_answer_reset_event` / `is_stream_end` (`stream_events.py`), `_emit_answer_reset_for_retry` and sentinel removal (`synthesis.py`), `done.answer_revised`. Word-split fallback no longer runs when `error_node` is set (it streamed the generic error text before the `PIPELINE_ERROR` frame). Frontend: `answer_reset` event, `dropPendingTokens()`. Tests: `test_chat_stream_lifecycle.py` (9), sentinel test in `test_synthesis_streaming.py`; sentinel loops in `test_synthesis_streaming.py`, `test_prompt_injection_guards.py`, `properties/test_synthesis_stream_properties.py`, `test_api_chat.py` switched to `drain_queue`. Verified: backend 1050 passed / 12 skipped, properties 2 passed, frontend 96 passed, `tsc` clean, ruff + lint-imports clean, live :8100 run shows verify/mode_router/mode_passthrough status after tokens. Not verified live: `answer_reset` (verify disabled on dev). UI "revised" note moved to STREAM-010 AC5. STREAM-004 snippets use `utc_now_naive()` (ruff `DTZ` since `da1fcd8`).
- 2026-12-18: STREAM-002 to STREAM-011 `done`, uncommitted.
  - Backend: `app/security/stream_redactor.py` (002); cooperative cancel through `StopSignal` (003); `chat_persistence.py`, placeholder rows, Alembic `0009` (004); heartbeat and SSE headers (005); `app/llm/errors.py` typed codes, timeouts, retries (006); `/v1` error chunk and `CHAT_V1_STREAM_MODE` (007); `app/chat_runs/` run log, `app/api/chat_runs.py` reattach and cancel, [ADR-0006](architecture/ADR-0006-chat-run-decoupled-from-response.md) (008); queued-token merge (009); recorded-stream fixtures under `tests/fixtures/llm_streams/` and `scripts/record_llm_stream.py` (011).
  - Frontend (004, 006, 008, 010): `streamChatRun` reattach with backoff and `SeqCursor`, `chat-turn.ts`, `hydrationVersion`, keyed markdown blocks, turn status notes with Retry, Stop through the cancel route.
  - Found in the browser pass and fixed: meta-line leak (`_withhold_meta_lines`), the revised note renamed to "Revised after streaming", duplicate error bubble, regenerate dropping the question. See [`engineering/issues.md`](engineering/issues.md).
  - Verified: backend 1479 passed / 14 skipped, properties 16 passed, ruff and lint-imports clean, Redis backend test against dev Redis 6380, frontend 121 passed, `tsc` clean.
  - Browser on :3100 (Metro Health / Patient Portal, qwen3.5): Stop keeps the partial answer (`interrupted`, `user_cancelled`) across reload; a reload 3 s after send reattaches and completes; a second tab streams the same run; a provider failure shows one failed row and Retry completes it; reattach replay honours `Last-Event-ID`; unknown run 404.
  - Not verified live: `answer_reset` (verify off on dev), the PII redaction path (no PII in dev evidence), `disconnect_timeout` after 30 s, and `server_restart`. Unit and route tests cover them.
- 2026-12-19: Follow-ups.
  - STREAM-011: recorded `ollama_qwen_recorded` and `ollama_qwen_recorded_unanswerable` from qwen3.5 with the prompts in `tests/fixtures/llm_streams/prompts/` (ShopMax PG-001 content). Recorded fixtures get invariant tests (streamed text equals the saved answer, no delimiter or meta line, citations within the evidence); constructed fixtures keep exact expectations. Neither recording reproduced the `has_sufficient_evidence` line, so the constructed test stays the regression for it.
  - CLI: Ctrl+C after `run_started` calls the cancel route (`docs/CLI.md`).
  - Verified: `test_stream_fixtures.py` 12 passed, CLI suite 34 passed, ruff clean on touched files.
