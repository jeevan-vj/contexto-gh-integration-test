# Harbour Bank — ISO 20022 Payments Switch Runbook

Owner: Apex Managed Services (payments roster)
Customer: Harbour Bank
System: ISO 20022 Payments Switch (Alliance Access + MQ bridge)

## Severity

| Symptom | Severity | Page |
|---------|----------|------|
| Outbound `pacs.008` success < 95% for 5m in a settlement window | SEV-1 | Payments IC + bank ops |
| `PEND_ACK` queue depth rising with `MQRC_MAX_CONNS_LIMIT` | SEV-1 | On-call |
| Single clearing house delayed, others healthy | SEV-2 | Roster |

## First 15 minutes

1. Confirm window: business-day month-end 16:00–18:30 NZST is the known stress period.
2. Check Alliance Access channel utilisation. If active channels == `MAX_CHANNELS`, treat as **HB-PMT-001**.
3. Join Slack `#hb-payments-incidents` and ensure Jira incident exists.
4. Freeze non-emergency deploys. Do not bounce MQ until CAB-approved channel change is understood.
5. Search Contexto for **HB-4412** / **HB-PMT-001** before inventing a new fix.

## Known recurrence: HB-PMT-001

Historical root cause (see HB-4412): Alliance Access **7.1.9** with `MAX_CHANNELS=20` exhausts MQ server-connection channels under month-end `pacs.008` burst. Messages sit `PEND_ACK`.

CAB-approved recovery (**CAB-8821**):

```yaml
alliance_bridge:
  MAX_CHANNELS: 80
  RETRY_IDEMPOTENCY: true
  ACK_WAIT_SECONDS: 45
```

Minimum vendor level: **AA 7.2.4**. Do not raise channels on 7.1.9 without the patch (advisory in vendor email).

## Rollback

If error budget burns after the change: revert `MAX_CHANNELS` to the last CAB value, keep `RETRY_IDEMPOTENCY=true`, and fail closed rather than duplicate settlement. Re-run `eom-settlement` canary before opening the window.
