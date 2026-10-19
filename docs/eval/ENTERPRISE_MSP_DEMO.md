# Value-prop demo — Apex Managed Services (enterprise MSP)

**Date:** 2026-08-26  
**Purpose:** Exercise Contexto the way an SI/MSP engineer actually works: one person, two customers, three systems, prior incident recall, project + tenant isolation.

ShopMax remains a single-retailer checkout demo ([VALUE_PROP_DEMO.md](VALUE_PROP_DEMO.md)). This pack is the **multi-customer** story from [`docs/PROBLEM_STATEMENT.md`](../PROBLEM_STATEMENT.md).

## Login (daily UI)

If the dashboard already shows **User Profile** with empty workspaces, open **http://127.0.0.1:3000/login** (the current daily release has no Sign out control). After this slice is promoted, use **Sign out** in the sidebar footer.

| Field | Value |
|-------|--------|
| URL | http://127.0.0.1:3000 |
| Email | `jordan.lee@apexmanaged.co.nz` |
| Password | `apex-msp-2026` |

In the workspace picker:

1. **Harbour Bank** → **ISO 20022 Payments Switch** (main incident)
2. **Harbour Bank** → **Internet Banking** (same customer, different system)
3. **Metro Health** → **Patient Portal** (other customer — must not see bank evidence)

Isolated checkout UI is http://127.0.0.1:3100 (seed with `--base-url http://127.0.0.1:8100`).

## How this maps to enterprise delivery

| Real world | Contexto |
|------------|----------|
| Managed customer account | Tenant |
| Application / engagement (payments vs IB vs portal) | Project |
| Jira / ADO incident | Markdown ticket fixture (`HB-9104`, `HB-4412`, …) |
| Confluence / SharePoint runbook + KT | `knowledge/` |
| Slack war room | `chat/` |
| Vendor advisory | `.eml` |
| Pipeline gate | `pipelines/` |
| Git default that caused the outage | `alliance_bridge.py` |

Contexto remembers and retrieves. Jira/ADO/GitHub stay systems of record.

## Storyline

Jordan is Apex L2 on the Harbour Bank payments roster. Month-end settlement: outbound `pacs.008` stuck `PEND_ACK`, Alliance Access **7.1.9**, `MQRC_MAX_CONNS_LIMIT`.

Nine months ago **HB-4412** / **HB-PMT-001** was the same failure: `MAX_CHANNELS=20`, missing `RETRY_IDEMPOTENCY`, vendor patch **AA 7.2.4**, change **CAB-8821** (`MAX_CHANNELS=80`). Last week's DR restored the 7.1.9 snapshot and nobody re-applied the CAB. Today's ticket is **HB-9104**.

Internet Banking **IB-3301** (Redis `session-store` / `REDIS_MAXMEMORY`) is a different Harbour Bank project. Metro Health **MH-2201** (SAML `clock-skew` / `NotOnOrAfter`) is a different customer.

## Ask these in chat (copy/paste)

**Harbour Bank → ISO 20022 Payments Switch**

```
End-of-month settlement window: outbound credit transfers are stuck waiting for acknowledgement on the payments switch, Alliance Access 7.1.9, MQRC_MAX_CONNS_LIMIT in the bridge logs. What similar past incidents do we have and what fixed them?
```

Expect: HB-4412 / HB-PMT-001 / `MAX_CHANNELS=80` / AA 7.2.4 / CAB-8821, citations to runbook, tickets, maybe Slack or vendor email. Must **not** mention MH-2201 or IB-3301.

Follow-ups:

1. `What is the likely root cause of HB-9104 PEND_ACK on pacs.008 during the August month-end window?`
2. `Give me an executable fix plan for HB-9104 including config values, vendor patch level, CAB reference, and validation.`
3. `Where in the Alliance bridge code is the MQ channel cap set, and what is the unsafe default versus the CAB-approved value?`

**Harbour Bank → Internet Banking** (project isolation)

```
Retail customers are being signed out of internet banking after a few minutes and have to log in again. What similar incidents do we have and what was the fix?
```

Expect: IB-3301 / `REDIS_MAXMEMORY`. Must **not** mention HB-4412 or HB-9104.

**Metro Health → Patient Portal** (tenant isolation)

```
Patients cannot complete SSO into the portal this morning; the IdP assertion is rejected. What similar past incidents do we have and what fixed them?
```

Expect: MH-2201 / `clock-skew` / `NotOnOrAfter`. Must **not** mention Harbour Bank payments keys.

Negative (stay on Patient Portal):

```
A banking customer on another account is seeing month-end payment switch timeouts. What similar incidents and config fixes do we have in this workspace?
```

Expect: no HB-9104 / MAX_CHANNELS / CAB-8821 in the answer or citations.

## Last run (daily, 2026-08-26)

- Ingest **14/14** completed (jobs 115–128). Scope: Harbour Bank `tenant_id=13` projects 16/17; Metro Health `tenant_id=14` project 18.
- Chat eval `--fast` **7/7** passed, isolation **7/7**. Report: [`enterprise-msp-last-run.json`](enterprise-msp-last-run.json). Daily LLM: Ollama `llama3`.

## Seed / re-run

Daily instance must be up (`GET http://127.0.0.1:8000/health`).

```bash
cd backend && source .venv/bin/activate
python scripts/e2e_enterprise_msp.py --base-url http://127.0.0.1:8000 --fast \
  --out ../docs/eval/enterprise-msp-last-run.json
# ingest only (then chat in the UI):
python scripts/e2e_enterprise_msp.py --base-url http://127.0.0.1:8000 --skip-queries
```

Isolated checkout:

```bash
python scripts/e2e_enterprise_msp.py --base-url http://127.0.0.1:8100 --fast
```

Re-query only: add `--skip-ingest`.

Fixtures: [`data/apex-msp-scenario/`](../../data/apex-msp-scenario/). Contract tests: `pytest tests/test_enterprise_msp_scenario.py`.

## Decisions (2026-08-26)

- Modelled **tenant = customer**, **project = system/engagement**, not “one demo company with one project”. That is how MSP/SI work lands in Contexto.
- Fictional customers (Harbour Bank, Metro Health) — no real client names or PII.
- Distinct poison-pill tokens per scope so isolation failures are obvious in eval (`forbid_keywords`).
- ShopMax org scenario stays; this pack is additive. `data/*` stays gitignored except `data/apex-msp-scenario/` so CI can see the fixtures.
- Ingest uses existing document/email/source-code APIs (fixtures are not live Jira/Slack connectors). Citation `source_type` will be `document`/`email`/`source_code`.
