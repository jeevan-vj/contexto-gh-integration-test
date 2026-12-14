# Value-prop demo — Apex Managed Services (enterprise MSP)

**Date:** 2026-08-26  
**Purpose:** Exercise Contexto the way an SI/MSP engineer actually works: one person, two customers, three systems, prior incident recall, project + tenant isolation.

ShopMax remains a single-retailer checkout demo ([VALUE_PROP_DEMO.md](VALUE_PROP_DEMO.md)). This pack is the **multi-customer** story from [`docs/PROBLEM_STATEMENT.md`](../PROBLEM_STATEMENT.md).

## Harness contract (2026-12-14)

An external harness needs the final scoped answer and the sources that support it. Test three boundaries:

1. `contexto ask --json` and `--no-stream` use `done.answer` over draft tokens. Accept tokens from older servers only after `done`. Reject incomplete streams.
2. The Model Context Protocol (MCP) server reserves standard output for protocol messages. Test tool discovery and dispatch from another process.
3. The Apex evaluator checks final answer facts, citation sources and scope separately. Require abstention without citations for unrelated evidence. Include the missed canary in HB-9312. Fail the run on any failed case.

Keep the existing graph, tenant filters and review process. Exclude production writes, model changes and autonomous remediation. Local model checks use synthetic data only.

## Run the local model check

Use this check to compare models on the same eight questions without seeding a running instance. Start Ollama locally with `llama3:latest` and `nomic-embed-text` installed. Run from the repository root:

```bash
cd backend
CONTEXTO_APEX_LOCAL_MODEL=llama3:latest .venv/bin/python -m pytest tests/test_apex_local_llm.py -v --show-capture=no
```

`test_apex_local_llm.py` splits fixture text, embeds it locally and builds an in-memory Qdrant index. It runs the graph with the specified modes and project personas. It checks retrieved scope, then scores the final answer and citations. This excludes connector parsing, the HTTP transport and the approval workflow. The HB-9312 ticket describes an earlier approval. The fixture does not create an approved resolution record.

Read `retrieved`, `cited` and `missing_patterns` on failures. A retrieved ticket can lack the passage with the actual fix. A source match proves attribution to a file, not that every claim follows from its contents. Review the answer before using it as a reference.

Decision (2026-12-14): `e2e_enterprise_msp.py` previously accepted unrelated fixes, credits from citation snippets and partial runs. Require all selected queries and ingest jobs to pass. `--fast` forces `pipeline`, so it cannot validate triage or deep modes. The API runner can create tenants and update project personas even with `--skip-ingest`.

`mode_nodes.py` now routes sufficiently detailed historical lookups to retrieval. The previous triage checklist blocked three such cases. `synthesis.py` and `verify.py` retain up to 900 characters of document evidence because the shorter previews omitted the actual fixes in IB-3301 and MH-2201. The prompt budget still applies. Only evidence in the prompt qualifies for citations.

### Local results (2026-12-14)

The stricter gate passed 1 of 8 cases on the original graph with `llama3:latest` and `nomic-embed-text`. After the triage and evidence changes, 3 of 8 passed: code lookup, Internet Banking and Patient Portal. The retrieved chunks stayed in scope. The model still proposed a portal fix for a banking question.

After the [scoped comparison check](../AGENT_MODES.md#scoped-comparisons-2026-12-14), the graph declined the unrelated question in both a targeted test and the final full run. The final run passed **4 of 8**: Q1 prior resolution, Q5 Internet Banking, Q6 Patient Portal and Q7 abstention. All eight passed the scope checks. Q1 and Q4 changed outcomes between runs, so treat the scores as observations, not repeatability guarantees.

Keep the quality gate open. Review these failures before relying on payment guidance:

- Q2 ranked the restore note first and cited it, but omitted the restore as the trigger and cited a later incident instead of the affected ticket.
- Q3 retrieved the change record eighth but omitted its identifier, citation and rollback instructions.
- Q4 returned insufficient evidence despite retrieving `alliance_bridge.py` second.
- Q8 identified the missed canary but omitted the queue-depth limit of 25 for 30 minutes and the supporting prior incident or change citation.

Trace which passages reach the prompt before changing retrieval. The current fallback in `synthesis.py` can attach the first sources when the model returns no valid citation IDs. A file match alone cannot verify the cause, the order of operations or the reopening conditions.

## Score incident recall offline (EKR-022)

Use the offline recall suite to check whether an evaluator rejects misleading responses before you score a live run. It needs no running instance, index or model. Run from `backend/`:

```bash
pytest -q tests/test_incident_recall_eval.py
python -m app.eval.incident_recall --out /tmp/recall-controls.json
```

The command exits nonzero if any correct control fails, or if any incorrect control does not fail exactly the checks it declares.

### Case schema

`data/apex-msp-scenario/recall_cases.json` holds 8 synthetic cases, one per required kind: `recurrence_12_month`, `same_symptom_different_cause`, `different_symptom_same_cause`, `changed_configuration`, `approved_not_executed`, `no_match`, `sibling_project` and `other_tenant`. `HB-5120` (expired certificate) exists only in this suite as the different-cause lookalike. Each case has these fields:

- **`tenant_key` / `project_key`**: the scope every retrieved item and citation must match
- **`question`, `evaluated_at`, `symptom_only`**: the question must not contain an expected incident ID. A `symptom_only` question contains no ticket IDs.
- **`disposition`**: `answer` or `abstain`
- **`candidate_evidence`**: the in-scope sources the case may draw on, with optional `incident_id`
- **`expected_incident_ids`**: prior incidents that retrieval must recover
- **`required_facts`**: `id`, a regex `pattern` and the `sources` that support it
- **`forbidden_claims`**: regex patterns the answer must not match
- **`extra_allowed_sources`**: citations that are acceptable without supporting a required fact
- **`controls`**: one `correct` response and one or more `incorrect` responses with `expect_failed_checks`

A response holds ranked `retrieved` items, a final `answer` and `citations`. Loading fails on an empty suite, duplicate IDs, missing scope, unknown or missing kinds, label leaks, or fact sources missing from candidate evidence.

### Metrics

`app/eval/incident_recall.py` scores each check independently:

- **`recall`**: distinct expected incident IDs among the top 5 in-scope retrieved items, divided by expected IDs. Repeated chunks count once. No-match cases report `null` and are excluded from the summary denominator.
- **`facts`**: every required pattern matches the final answer, and at least one of its assigned sources is cited
- **`citations`**: at least one citation, and every citation supports a required fact or appears in `extra_allowed_sources`
- **`forbidden`**: no forbidden pattern matches the answer
- **`abstention`**: abstain cases return the insufficient-evidence response with zero citations. Answer cases must not abstain.
- **`scope`**: every retrieved item and citation carries the case tenant and project. A missing key fails.

Fact and forbidden checks are regex proxies over the answer text. They catch the phrasings in the suite tests: a reversed patch and cap order, a missing threshold, a denied restore and a false success claim. A reworded wrong claim can still pass, and a correct answer that quotes a forbidden phrase to rule it out can fail. They do not prove semantic entailment, so review the cited passages before trusting a live result.

The top 5 counts retrieved positions, not distinct sources. Five repeated chunks ahead of an expected incident give recall 0 for that incident. Recall trusts the `incident_id` on each retrieved item, and citations are not cross-checked against `retrieved`.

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

Expect: an explicit insufficient-evidence response without citations. An unrelated patient portal workaround fails even if it contains no banking terms.

## Extra payments evidence (2026-11-12)

Ingested into daily Harbour Bank project 16 (jobs 129–131) and listed in `manifest.json`:

- `knowledge/CAB-8821-change-record.md`: re-apply order, canary `EOM-CANARY-4412`, `pend_ack_depth` gate
- `knowledge/dr-restore-chg-1908.md`: snapshot `dr-akl-payments-2026-08-19`, change `CHG-DR-1908`
- `knowledge/alliance-bridge-config-catalog.md`: `acquire_channel` and the `20` / `15` code defaults versus CAB-8821

Same-day UI check on `llama3` (sessions 78–81): dense search already ranked these files, and fix-plan / research cited them. Root-cause mode replaced the answer with an unsupported-claim notice. The fix-plan side panel stayed a generic rollback checklist.

## Historical run (daily, 2026-08-26)

The older seven-case score below predates the stricter gate. The banking question in the patient portal scope passed despite an unrelated SAML recommendation. Do not compare that score with the eight-case run.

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

Fixtures: [`data/apex-msp-scenario/`](../../data/apex-msp-scenario/). Contract tests: `pytest tests/test_enterprise_msp_scenario.py tests/test_apex_ingest_completion.py`.

### Ingest completion gate (EKR-021, 2026-12-14)

Chat queries start only after every manifest entry reports `completed`. The runner polls `GET /api/ingest/status/{job_id}` once a second until each job finishes or `--job-timeout` (default 180 seconds per job) passes. It no longer sleeps for a fixed two seconds.

Each `ingest[].body` in the report records `status`, `events` (every status observed, in order) and `reason`. These outcomes stop the run before any chat request, set `queries_blocked` and exit 1:

| `status` | `reason` |
| --- | --- |
| `failed` | `job failed` |
| `error` | `upload HTTP <code>`, `upload failed: <exception>`, `pending response without job_id`, `invalid job_id '<value>'` or `status read failed: <exception>` |
| `denied` | `status read HTTP <code>` (for example 403 or 404) |
| `unknown` | `unknown job status '<value>'`, `unreadable upload body` or `unreadable status body` |
| `timeout` | `timed out after <n>s; last status <value>` |

`coverage` compares the report to the manifest by path, tenant and project. It lists `missing`, `duplicates`, `unexpected` and `incomplete` entries, and `ok` is true only when all 18 entries completed once. `--skip-queries` still waits for completion. `--skip-ingest` sends no upload or status requests. Using both flags exits 1.

## Decisions (2026-08-26)

- Modelled **tenant = customer**, **project = system/engagement**, not “one demo company with one project”. That is how MSP/SI work lands in Contexto.
- Fictional customers (Harbour Bank, Metro Health) — no real client names or PII.
- Distinct poison-pill tokens per scope so isolation failures are obvious in eval (`forbid_keywords`).
- ShopMax org scenario stays; this pack is additive. `data/*` stays gitignored except `data/apex-msp-scenario/` so CI can see the fixtures.
- Ingest uses existing document/email/source-code APIs (fixtures are not live Jira/Slack connectors). Citation `source_type` will be `document`/`email`/`source_code`.

## Answer fidelity (2026-11-12)

Harbour Bank chats on the daily UI kept a streamed answer on screen and stored only the verifier tombstone. The model emitted `___CITATIONS_JSON` without the closing underscores, so synthesis replaced the prose with the insufficient-evidence sentence and verify deleted it. Approving a fix plan also projected the generic rollback (`redeploy previous snapshot`) instead of the approved steps.

The checkout now keeps the prose before that marker, sends the saved answer on SSE `done`, leaves a multi-line answer in place when the unsupported claim is a refusal, and projects approved `root_causes` / `fix_steps` ahead of the mode template. Recorded in [`docs/engineering/issues.md`](../engineering/issues.md). The daily process on `:3000` / `:8000` is still the previous release, so the browser will not show this until that release is promoted.
