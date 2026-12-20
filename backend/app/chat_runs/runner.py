"""Producer side of a chat run: copy SSE frames from the chat generator into the run event log."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncGenerator
from typing import Protocol

from app.chat_runs.event_log import TERMINAL_EVENTS, RunEventLog
from app.logging import get_logger

logger = get_logger(__name__)


class StopSignal(Protocol):
    async def stop_reason(self) -> str | None: ...


class Disconnectable(Protocol):
    async def is_disconnected(self) -> bool: ...


class RequestStopSignal:
    """Stops a direct (untracked) stream when its HTTP client goes away, as `/v1` does."""

    def __init__(self, request: Disconnectable) -> None:
        self._request = request

    async def stop_reason(self) -> str | None:
        return "client_disconnected" if await self._request.is_disconnected() else None


class RunStopSignal:
    """Stops a run on an explicit cancel, or when no response has tailed it for `grace_seconds`."""

    def __init__(self, log: RunEventLog, run_id: str, grace_seconds: float) -> None:
        self._log = log
        self._run_id = run_id
        self._grace = grace_seconds
        self.reason: str | None = None

    async def stop_reason(self) -> str | None:
        if self.reason is None:
            if await self._log.cancel_requested(self._run_id):
                self.reason = "user_cancelled"
            else:
                seen = await self._log.last_subscriber_seen(self._run_id)
                if seen is None or time.time() - seen > self._grace:
                    self.reason = "disconnect_timeout"
        return self.reason


def parse_sse_frame(frame: bytes) -> tuple[str, dict] | None:
    """Return `(type, payload)` for a `data:` frame, or None for comments such as heartbeats."""
    text = frame.decode("utf-8").strip()
    if not text.startswith("data: "):
        return None
    event = json.loads(text[len("data: ") :])
    return event["type"], event["payload"]


async def pump_run(log: RunEventLog, run_id: str, frames: AsyncGenerator[bytes, None], stop: StopSignal) -> None:
    """Drive the chat generator to completion and guarantee the log ends with one terminal frame."""
    last_type: str | None = None
    try:
        async for frame in frames:
            parsed = parse_sse_frame(frame)
            if parsed is None:
                continue
            last_type = parsed[0]
            await log.append(run_id, *parsed)
    except Exception as exc:
        logger.error("chat_run_producer_failed", run_id=run_id, error=str(exc), exc_info=True)
        last_type = "error"
        await log.append(run_id, "error", {"code": "STREAM_FAILED", "message": "Stream failed", "retryable": True})
    finally:
        await frames.aclose()
        if last_type not in TERMINAL_EVENTS:
            reason = await stop.stop_reason() or "server_error"
            await log.append(run_id, "run_interrupted", {"reason": reason})
        await log.mark_terminal(run_id)
