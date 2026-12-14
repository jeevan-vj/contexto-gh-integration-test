# CAB-8821 — Re-apply Alliance Access channel change

**Change:** CAB-8821  
**Customer:** Harbour Bank  
**System:** ISO 20022 Payments Switch  
**Status:** Approved 2025-11-28. Must be re-applied after DR. Re-apply window: **CHG-DR-1908**.  
**Related incidents:** HB-4412 (resolved), HB-9104 (open), pattern **HB-PMT-001**

## Order of operations

Do not raise `MAX_CHANNELS` on Alliance Access **7.1.9**. The vendor advisory rejects that. Order is:

1. Deploy Alliance Access **AA 7.2.4**.
2. Then set the bridge environment (do not edit the fallback constant in `alliance_bridge.py`):

```yaml
alliance_bridge:
  MAX_CHANNELS: 80
  RETRY_IDEMPOTENCY: true
  ACK_WAIT_SECONDS: 45
```

3. Drain `PEND_ACK` with the idempotent replay job. Do not resubmit the batch from the portal.

## Validation gate

1. Send canary batch **EOM-CANARY-4412** (50 `pacs.008` payments).
2. `pend_ack_depth` must stay at or below **25** for 30 minutes.
3. Duplicate settlement count must stay **0**.
4. `PEND_ACK` rate must stay under **0.5%** for that same 30 minutes.
5. Only then open the month-end window.

## Rollback

If the error budget burns after the change, roll the image back only together with the config. If AA 7.2.4 stays, do not drop `MAX_CHANNELS` below 80. If both are rolled back, restore `MAX_CHANNELS=20` and keep `RETRY_IDEMPOTENCY=true`. Fail closed. Re-run canary **EOM-CANARY-4412** before the window opens again.
