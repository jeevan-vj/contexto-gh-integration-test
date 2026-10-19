# Jira Issue HB-4412 (Resolved)

**Type:** Incident  
**Project:** HB  
**Priority:** Highest  
**Status:** Done  
**Resolved:** 2025-11-28  
**Resolution:** Fixed  
**Labels:** payments-switch, hb-pmt-001, month-end, resolved  
**Components:** Alliance Access, MQ Bridge

## Summary

Month-end `pacs.008` stuck `PEND_ACK` — MQ channel exhaustion (HB-PMT-001)

## Description

During the November settlement window, outbound credits stalled. Bridge logs showed `MQRC_MAX_CONNS_LIMIT`. Alliance Access 7.1.9 reported 20/20 channels in use. Same class as known issue HB-PMT-001.

## Root cause

`MAX_CHANNELS=20` hardcoded default in `alliance_bridge.py` plus missing `RETRY_IDEMPOTENCY`. Burst of in-flight acks exhausted MQ server-connection channels.

## Fix applied

1. Deployed Alliance Access **AA 7.2.4**
2. Set `MAX_CHANNELS=80`, `RETRY_IDEMPOTENCY=true`, `ACK_WAIT_SECONDS=45`
3. Change record **CAB-8821** approved by Harbour Bank CAB
4. Idempotent replay of `PEND_ACK` batch (no portal resubmit)

## Validation

- Next month-end window: timeout/`PEND_ACK` rate 0.12%
- Zero duplicate credits

## Linked knowledge

- KB: HB-PMT-001
- Code: `alliance_bridge.py` `MAX_CHANNELS`
- PR: harbour-payments-switch#441
