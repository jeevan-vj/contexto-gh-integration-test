# KT session — Harbour Bank month-end settlement (2025-12-04)

Attendees: Priya (Apex L2, outgoing), Jordan Lee (incoming roster), Harbour Bank payments ops.

## Why this window hurts

Month-end concentrates `pacs.008` volume into ~90 minutes. The MQ listener in `alliance_bridge.py` opens one server-connection channel per in-flight ack. On Alliance Access 7.1.9 the default `MAX_CHANNELS=20` is a hard stop. That is **HB-PMT-001**.

## What we actually did on HB-4412

- Emergency CAB-8821: `MAX_CHANNELS=80`, `RETRY_IDEMPOTENCY=true`.
- Vendor patched the box to **AA 7.2.4** the next change weekend.
- Validation: settlement window completed with PEND_ACK < 0.2% and no duplicate credits.

## Traps for the next engineer

- DR tests restore the 7.1.9 VM snapshot. The snapshot does **not** include CAB-8821. Always diff `MAX_CHANNELS` after DR.
- Internet banking session issues are a different system. Do not chase portal Redis when the switch is `PEND_ACK`.
- Never quote customer account numbers in chat; cite Jira + runbook only.
