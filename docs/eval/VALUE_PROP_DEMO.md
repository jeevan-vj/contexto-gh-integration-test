ShopMax remains a single-retailer checkout demo. For the multi-customer MSP story (one L2 engineer, two tenants, three projects), use [`ENTERPRISE_MSP_DEMO.md`](ENTERPRISE_MSP_DEMO.md).

# Value-Prop Demo — ShopMax Org Scenario

**Date:** 2026-08-13  
**Purpose:** Prove Contexto’s unique job — recover similar past resolutions across docs, KT, tickets, chat, email, and code with citations — on a real local tenant.

## Login (UI)

| Field | Value |
|-------|--------|
| URL | http://localhost:3000 |
| Email | `org-scenario@shopmax.com` |
| Password | `org-scenario-pass-2026` |
| Tenant | **ShopMax Org Scenario** (`tenant_id=12`) |
| Project | **Checkout Platform** (`project_id=15`) |

Select the tenant/project in the workspace picker before chatting.

## What’s in the memory

Ingested via `backend/scripts/e2e_org_scenario.py` (fixtures under `data/shopmax-org-scenario/` + `data/ecommerce-kb/` + `data/ecommerce-src/`):

| Kind | Examples |
|------|----------|
| Specs / known issues | `payment-known-issues.md` (PG-001, PG-002), gateway/order/inventory/portal specs |
| KT sessions | `kt-session-checkout-flow.md`, `kt-session-incident-response.md` |
| Tickets | `SHOP-8841-payment-timeouts.md` (open), `SHOP-2201-resolved-pool-exhaustion.md` (prior fix) |
| GitHub | `issue-912-pool-exhausted.md`, `pr-905-pool-fix.md` |
| Runbook / chat / CI / email | runbook, Slack/Teams threads, pipeline `#4412`, Northstar escalation email |
| Source code | `shopmax-checkout-platform` zip (`payment_gateway.py` pool defaults) |

## Storyline to demo

Flash sale → checkout **Gateway timeout** on payment-gateway **3.1.9** → new ticket **SHOP-8841** → historically same as **PG-001** / **SHOP-2201** (connection pool exhaustion) → prior fix: raise `pool_size`, enable `PAYMENT_POOL_RETRY_*`, deploy **≥ v3.2.1**.

### Ask this in chat (copy/paste)

```
In prod during Flash Friday, checkout payments fail with Gateway timeout on payment-gateway 3.1.9. What similar past incidents do we have and what fixed them?
```

**Expect:** PG-001 / pool exhaustion / v3.2.1 (or SHOP-2201), plus citation cards to `payment-known-issues.md`, SHOP tickets, runbook, and/or KT.

### Follow-ups

1. `What is the likely root cause of SHOP-8841?` → pool exhaustion / PG-001  
2. `Give me a fix plan with config values and validation.` → `pool_size` 100, `PAYMENT_POOL_RETRY_*`, rollback  
3. `If support tells customers to retry payments, what duplicate-charge risk should we avoid?` → idempotency / PG-002  

## Machine proof (already run)

```bash
cd backend && source .venv/bin/activate
python scripts/e2e_org_scenario.py --fast --out ../docs/eval/org-scenario-last-run.json
```

**Result (2026-08-13):** Ingest **20/20**, Queries **6/6** passed keyword+citation checks. Report: `docs/eval/org-scenario-last-run.json`.

Live MCP ask on tenant 12 / project 15 returned **PG-001** + **SHOP-8841** with citations to known-issues, ticket, email, and runbook.

## Re-seed

```bash
# backend + postgres + qdrant must be up
cd backend && source .venv/bin/activate
python scripts/e2e_org_scenario.py --out ../docs/eval/org-scenario-last-run.json
# or re-query only:
python scripts/e2e_org_scenario.py --skip-ingest --fast --tenant-id 12 --project-id 15
```

## What this proves that generic tools don’t

- Cross-source **incident memory** for one tenant/project (not a single wiki or ticket search).
- **Prior resolution recall** (PG-001 / SHOP-2201) when a lookalike incident (SHOP-8841) appears months later.
- **Cited** guidance (specs, KT, tickets, email, code) instead of ungrounded chat.
