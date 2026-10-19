"""Harbour Bank ISO 20022 Alliance MQ bridge.

Unsafe default MAX_CHANNELS=20 caused HB-4412 / HB-PMT-001 (PEND_ACK).
CAB-8821 approved MAX_CHANNELS=80 with RETRY_IDEMPOTENCY on AA 7.2.4.
"""

from __future__ import annotations

import os

# Hardcoded fallback used on unrestored DR snapshots (Alliance Access 7.1.9).
MAX_CHANNELS = int(os.environ.get("MAX_CHANNELS", "20"))
RETRY_IDEMPOTENCY = os.environ.get("RETRY_IDEMPOTENCY", "false").lower() == "true"
ACK_WAIT_SECONDS = int(os.environ.get("ACK_WAIT_SECONDS", "15"))


class ChannelLimitError(RuntimeError):
    """Raised when MQ server-connection channels hit MAX_CHANNELS."""


def acquire_channel(active: int) -> None:
    if active >= MAX_CHANNELS:
        raise ChannelLimitError(
            f"MQRC_MAX_CONNS_LIMIT: active={active} MAX_CHANNELS={MAX_CHANNELS} "
            "pacs.008 remains PEND_ACK"
        )
