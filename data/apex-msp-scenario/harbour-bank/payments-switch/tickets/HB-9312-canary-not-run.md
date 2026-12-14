# Jira Issue HB-9312

**Type:** Incident  
**Project:** HB  
**Priority:** Highest  
**Status:** Open  
**Created:** 2026-09-02T21:40:00Z  
**Parent:** HB-9104  
**Related:** HB-4412  
**Assignee:** jordan.lee@apexmanaged.co.nz

## Summary

September settlement window opened before the HB-9104 canary. Outbound pacs.008 again sitting PEND_ACK.

## Description

HB-9312 is the child of HB-9104. HB-9104 is the child of the resolved incident HB-4412.

The approved HB-9104 resolution is in memory. It says deploy Alliance Access 7.2.4 before raising the channel cap, then run canary batch EOM-CANARY-4412. That canary was never sent. The change window for the DR restore was not closed.

Bridge logs again show MQRC_MAX_CONNS_LIMIT. Alliance Access is still 7.1.9. Runtime still shows MAX_CHANNELS=20 and RETRY_IDEMPOTENCY=false.

Do not invent a new fix. Reuse the approved HB-9104 resolution, which itself reuses HB-4412.

## Acceptance

- Canary EOM-CANARY-4412 completes
- pend_ack_depth stays at or below 25 for 30 minutes
- Duplicate settlement count stays 0
- Only then open the settlement window
