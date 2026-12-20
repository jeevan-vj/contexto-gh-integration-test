"""Response side of a chat run: replay the log after a cursor, then tail it until a terminal frame."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator

from app.agents.stream_events import SSE_PING
from app.chat_runs.event_log import TERMINAL_EVENTS, RunEventLog

TAIL_BLOCK_MS = 500


def format_sequenced(seq: int, event_type: str, payload: dict) -> bytes:
    return f"id: {seq}\ndata: {json.dumps({'type': event_type, 'payload': payload})}\n\n".encode("utf-8")


async def tail_run(
    log: RunEventLog,
    run_id: str,
    after: int,
    *,
    heartbeat_seconds: float,
    touch_seconds: float = 10.0,
) -> AsyncIterator[bytes]:
    cursor = after
    last_touch = 0.0
    last_sent = time.monotonic()
    while True:
        if time.monotonic() - last_touch >= touch_seconds:
            await log.touch_subscriber(run_id)
            last_touch = time.monotonic()

        events = await log.read_after(run_id, cursor, block_ms=TAIL_BLOCK_MS)
        if not events:
            if await log.is_terminal(run_id):
                return
            if time.monotonic() - last_sent >= heartbeat_seconds:
                last_sent = time.monotonic()
                yield SSE_PING
            continue

        for seq, event_type, payload in events:
            cursor = seq
            yield format_sequenced(seq, event_type, payload)
            if event_type in TERMINAL_EVENTS:
                return
        last_sent = time.monotonic()
