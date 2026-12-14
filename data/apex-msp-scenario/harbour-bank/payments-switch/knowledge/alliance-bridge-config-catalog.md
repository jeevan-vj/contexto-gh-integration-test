# Alliance bridge config catalog

**Repo:** harbour-payments-switch  
**File:** `alliance_bridge.py`  
**Customer:** Harbour Bank, ISO 20022 Payments Switch  
**Incidents:** HB-4412, HB-9104, pattern HB-PMT-001, change CAB-8821

## Where the cap is set

`acquire_channel(active)` raises `ChannelLimitError` when `active >= MAX_CHANNELS`. The exception text is `MQRC_MAX_CONNS_LIMIT` and it leaves the in-flight `pacs.008` in `PEND_ACK`.

The unsafe default is the environment fallback, not a comment:

```python
MAX_CHANNELS = int(os.environ.get("MAX_CHANNELS", "20"))
RETRY_IDEMPOTENCY = os.environ.get("RETRY_IDEMPOTENCY", "false").lower() == "true"
ACK_WAIT_SECONDS = int(os.environ.get("ACK_WAIT_SECONDS", "15"))
```

| Name | Unsafe default in code | CAB-8821 value |
| --- | --- | --- |
| MAX_CHANNELS | 20 | 80 |
| RETRY_IDEMPOTENCY | false | true |
| ACK_WAIT_SECONDS | 15 | 45 |

## What not to change

Do not edit the `"20"` fallback as the production fix. DR snapshot `dr-akl-payments-2026-08-19` restored `bridge.env`, which is why the process is back on the default. The fix is **CHG-DR-1908**: deploy Alliance Access **AA 7.2.4**, then set the three environment values. Raising `MAX_CHANNELS` while the image is still **7.1.9** is rejected by the vendor advisory.
