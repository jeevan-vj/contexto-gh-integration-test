"""Incremental redaction for streamed answer text.

Text is released only at a whitespace boundary at least `holdback` characters behind
the stream head, and only where redacting both sides separately gives the same text as
redacting them together. The PII patterns run in sequence, so a safe cut cannot be
predicted from raw-text match spans alone.
"""

from __future__ import annotations

from app.security.guardrails import redact_pii, redact_tenant_leaks

DEFAULT_HOLDBACK_CHARS = 64
MAX_CUT_CANDIDATES = 8


class StreamRedactor:
    def __init__(self, forbidden_names: list[str], holdback: int = DEFAULT_HOLDBACK_CHARS) -> None:
        self._names = [name for name in forbidden_names if name]
        longest = max((len(name) for name in self._names), default=0)
        self.holdback = max(holdback, longest + 1)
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

    def _redact(self, raw: str, *, log: bool) -> str:
        return redact_pii(redact_tenant_leaks(raw, self._names, log=log), log=log)

    def _emit(self, raw: str) -> str:
        safe = self._redact(raw, log=True)
        self.emitted += safe
        return safe

    def _safe_cut(self) -> int:
        pending = self._pending
        limit = len(pending) - self.holdback
        if limit <= 0:
            return 0
        whole = self._redact(pending, log=False)
        tried = 0
        for index in range(limit, 0, -1):
            if not pending[index - 1].isspace():
                continue
            if self._redact(pending[:index], log=False) + self._redact(pending[index:], log=False) == whole:
                return index
            tried += 1
            if tried >= MAX_CUT_CANDIDATES:
                return 0
        return 0
