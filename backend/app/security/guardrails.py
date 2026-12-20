import re

from app.logging import get_logger

PII_PATTERNS = [
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
]

logger = get_logger(__name__)


def redact_pii(text: str, *, log: bool = True) -> str:
    output = text
    redaction_count = 0
    for pattern in PII_PATTERNS:
        output, count = pattern.subn("[REDACTED]", output)
        redaction_count += count
    if log and redaction_count > 0:
        logger.warning("pii_redacted", redaction_count=redaction_count)
    return output


def redact_tenant_leaks(text: str, forbidden_names: list[str], *, log: bool = True) -> str:
    output = text
    redaction_count = 0
    for name in forbidden_names:
        if not name:
            continue
        output, count = re.subn(re.escape(name), "[REDACTED_TENANT]", output, flags=re.IGNORECASE)
        redaction_count += count
    if log and redaction_count > 0:
        logger.warning("tenant_leak_redacted", redaction_count=redaction_count)
    return output
