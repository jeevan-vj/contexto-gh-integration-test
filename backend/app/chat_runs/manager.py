"""Process-level registry that keeps chat run producer tasks alive after their response ends."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

from app.logging import get_logger

logger = get_logger(__name__)


class RunRegistry:
    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task] = {}

    def start(self, run_id: str, coro: Coroutine[Any, Any, None]) -> asyncio.Task:
        task = asyncio.create_task(coro, name=f"chat-run-{run_id}")
        self._tasks[run_id] = task
        task.add_done_callback(lambda done: self._finished(run_id, done))
        return task

    def is_running(self, run_id: str) -> bool:
        task = self._tasks.get(run_id)
        return task is not None and not task.done()

    def _finished(self, run_id: str, task: asyncio.Task) -> None:
        self._tasks.pop(run_id, None)
        if not task.cancelled() and task.exception() is not None:
            logger.error("chat_run_task_failed", run_id=run_id, error=str(task.exception()))


run_registry = RunRegistry()
