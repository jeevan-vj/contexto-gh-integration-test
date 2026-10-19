# Harbour Bank — Internet Banking session runbook

Owner: Apex Managed Services (digital roster)
Customer: Harbour Bank
System: Internet Banking (OIDC + Redis session-store)

## Severity

| Symptom | Severity |
|---------|----------|
| Forced re-login rate > 5% of sessions in 10m | SEV-2 |
| Auth code exchange 5xx | SEV-1 |

## Session drops

If customers bounce at the password wall after a few minutes, inspect Redis `session-store` used memory vs `REDIS_MAXMEMORY`. Eviction of session keys is **IB-3301**.

Do not treat this as a payments or settlement problem. This project does not operate the ISO switch.

## Approved recovery (IB-3301)

```yaml
session-store:
  REDIS_MAXMEMORY: 4gb
  maxmemory-policy: volatile-ttl
  session_ttl_seconds: 1800
```

Raise memory before changing TTL. Validate with `session_eviction_rate` < 0.1%.
