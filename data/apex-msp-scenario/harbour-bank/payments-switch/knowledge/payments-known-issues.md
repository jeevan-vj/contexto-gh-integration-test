# Harbour Bank Payments Switch — Known Issues

## HB-PMT-001 — Month-end MQ channel exhaustion (`PEND_ACK`)

**Status:** Recurring  
**First seen:** 2025-11 (HB-4412)  
**Symptom:** Outbound ISO 20022 `pacs.008` remain `PEND_ACK`. Bridge logs `MQRC_MAX_CONNS_LIMIT`. Alliance Access reports channels at cap.

**Environment fingerprint**

- Alliance Access **7.1.9** (fixed in **7.2.4**)
- `MAX_CHANNELS=20` (approved value is **80** via CAB-8821)
- `RETRY_IDEMPOTENCY` off → retries can double-post if ops retry from the portal

**Resolution pattern**

1. Confirm not a network partition (clearing house ping OK).
2. Apply AA **7.2.4** if still on 7.1.9.
3. Set `MAX_CHANNELS=80` and `RETRY_IDEMPOTENCY=true` per CAB-8821.
4. Drain `PEND_ACK` with the idempotent replay job — never manual duplicate submit.

**Related:** HB-4412 (resolved), HB-9104 (open lookalike).

## HB-PMT-002 — Duplicate settlement if portal retry without idempotency

Do not instruct operations to "just resubmit" a `PEND_ACK` batch. Require `RETRY_IDEMPOTENCY=true` and the original instruction ID.
