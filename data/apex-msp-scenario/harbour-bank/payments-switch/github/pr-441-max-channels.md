# GitHub PR harbour-payments-switch#441 (merged)

**Title:** Raise MQ MAX_CHANNELS and enable idempotent retry  
**Merged:** 2025-11-29  
**Linked:** HB-4412, CAB-8821

## Why

HB-4412 month-end `PEND_ACK` / `MQRC_MAX_CONNS_LIMIT` on Alliance Access 7.1.9. Known issue HB-PMT-001.

## Change

```python
MAX_CHANNELS = int(os.environ.get("MAX_CHANNELS", "80"))  # was default 20
RETRY_IDEMPOTENCY = os.environ.get("RETRY_IDEMPOTENCY", "true").lower() == "true"
```

Default in repo after this PR is 80 to match CAB-8821. Unsafe fallback of 20 remains only if env is unset on an old 7.1.9 box.

## Validation

- Staging replay of November `pacs.008` volume: no `MQRC_MAX_CONNS_LIMIT`
- Duplicate-submit test blocked when `RETRY_IDEMPOTENCY=true`
