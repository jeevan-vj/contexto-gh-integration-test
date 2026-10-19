# Jira Issue HB-9104

**Type:** Incident  
**Project:** HB  
**Priority:** Highest  
**Status:** Open  
**Created:** 2026-08-26T04:10:00Z  
**Reporter:** harbour.ops@harbourbank.example  
**Assignee:** jordan.lee@apexmanaged.co.nz  
**Labels:** payments-switch, sev-1, month-end  
**Components:** Alliance Access, MQ Bridge

## Summary

End-of-month outbound credits stuck `PEND_ACK` on Alliance Access 7.1.9

## Description

Starting ~16:05 NZST in the August settlement window, operations report `pacs.008` remaining `PEND_ACK`. Grafana `pend_ack_depth` climbing. Bridge logs:

> MQRC_MAX_CONNS_LIMIT — channel MAX_CHANNELS reached

Alliance Access image is **7.1.9** (below known-good **7.2.4**). Runtime still shows `MAX_CHANNELS=20`.

Looks like **HB-4412** / **HB-PMT-001**. Last DR test restored the 7.1.9 snapshot; CAB-8821 may not have been re-applied.

## Environment

- Site: prod-akl-payments
- Window: 2026-08 month-end
- Alliance Access: 7.1.9
- Bridge config: `MAX_CHANNELS=20`, `RETRY_IDEMPOTENCY=false`

## Acceptance / resolution criteria

- `PEND_ACK` rate < 0.5% for 30 minutes in window
- No duplicate settlements
- RCA linked to HB-PMT-001 if confirmed; CAB-8821 re-applied
