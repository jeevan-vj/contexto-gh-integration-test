# Apex Managed Services — Enterprise MSP fixture

**Date:** 2026-08-26

Fictional SI (Datacom-shaped): one L2 engineer jumps between **customers** (Contexto tenants) and **systems** (projects). Knowledge stays in Jira, Confluence-style runbooks, Slack, email, pipelines, and git. Contexto is the memory layer — it does not replace those systems of record.

## Who you log in as

| Field | Value |
|-------|--------|
| Name | Jordan Lee (Apex L2, payments + portal roster) |
| Email | `jordan.lee@apexmanaged.co.nz` |
| Password | `apex-msp-2026` |

Jordan is a member of both customer tenants (admin on each so ingest/demo works).

## Customers and projects

| Tenant (customer) | Project (engagement) | Stack |
|-------------------|----------------------|--------|
| **Harbour Bank** | **ISO 20022 Payments Switch** | Alliance Access, MQ, `pacs.008` |
| **Harbour Bank** | **Internet Banking** | OIDC, Redis `session-store` |
| **Metro Health** | **Patient Portal** | SAML IdP, `NHI-lookup` |

Same bank, two projects: payments vs internet banking must not answer each other's incidents.
Two customers: Metro Health must never see Harbour Bank evidence.

## Storyline (HB-9104)

- **2025-11 (resolved):** P1 **HB-4412** / known issue **HB-PMT-001** — month-end `PEND_ACK` on `pacs.008`, `MQRC_MAX_CONNS_LIMIT`, Alliance Access **7.1.9**, `MAX_CHANNELS=20`. Fix: `MAX_CHANNELS=80`, `RETRY_IDEMPOTENCY=true`, vendor patch **AA 7.2.4**, change **CAB-8821**.
- **2026-08-26 (open):** **HB-9104** — same window, same symptoms. DR test rolled AA back to 7.1.9 and nobody re-applied CAB-8821.

Internet Banking noise: **IB-3301** Redis `REDIS_MAXMEMORY` eviction (must not be the payments answer).
Metro Health poison pill: **MH-2201** SAML `clock-skew` / `NotOnOrAfter` (must never appear in Harbour Bank chat).

## What this proves

1. Recurring customer incident recall across tickets, runbook, KT, Slack, pipeline, vendor email, and code.
2. Project scoping inside one customer.
3. Tenant isolation for an MSP engineer who works both accounts.
