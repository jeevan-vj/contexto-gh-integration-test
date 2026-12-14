# DR restore note — CHG-DR-1908

**Customer:** Harbour Bank  
**System:** ISO 20022 Payments Switch, site prod-akl-payments  
**Date of restore:** 2026-08-19  
**Snapshot:** `dr-akl-payments-2026-08-19`  
**Follow-up change:** **CHG-DR-1908** (not run before the August month-end window)

## What the restore put back

The snapshot predates CAB-8821. After restore, production showed:

| Setting | After DR restore | CAB-8821 approved |
| --- | --- | --- |
| Alliance Access | 7.1.9 | AA 7.2.4 |
| MAX_CHANNELS | 20 | 80 |
| RETRY_IDEMPOTENCY | false | true |
| ACK_WAIT_SECONDS | 15 (code default) | 45 |
| Bridge env file | `bridge.env` from the pre-CAB snapshot | patched env on 7.2.4 |

## Why HB-9104 started

This restore is the direct cause of **HB-9104**. It is not a new MQ defect. The August month-end `pacs.008` burst hit the restored cap and logged `MQRC_MAX_CONNS_LIMIT`. Messages sat `PEND_ACK`. The same fingerprint is **HB-4412** / **HB-PMT-001**.

Nobody scheduled **CHG-DR-1908** to re-apply CAB-8821 before the 2026-08-26 settlement window (16:05 NZST). Grafana `pend_ack_depth` climbed from that point.

## Required next action

Run **CHG-DR-1908**: patch to AA 7.2.4 first, then apply the CAB environment, then pass canary **EOM-CANARY-4412**. Do not bounce MQ as the fix.
