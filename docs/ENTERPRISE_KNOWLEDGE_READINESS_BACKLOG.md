# Make Contexto ready for enterprise knowledge use

Last updated: 2026-12-14

Content type: Reference  
Status: Active backlog

This backlog turns the enterprise knowledge review into claimable, PR-sized slices. Each agent picks one ready item, writes tests before production code, implements only that item, and records independent validation evidence.

The goal is to make Contexto a trusted enterprise incident-memory and knowledge-retrieval layer. Contexto continues to integrate with systems of record. It does not become a wiki authoring tool, ticket tracker, team messenger, or general business graph.

## How agents use this backlog

1. Pick the highest-priority `todo` item whose dependencies are `done`.
2. Confirm that no other `in_progress` item lists the same primary target files.
3. Change `Status` to `in_progress`. Set `Claim` to the factory run ID.
4. Start a factory run:

```text
/factory-run Implement EKR-001 from docs/ENTERPRISE_KNOWLEDGE_READINESS_BACKLOG.md only. Claim the item before planning.
```

5. Follow spec-driven test-driven development. Add failing tests before production code.
6. Run every required verification command listed on the item.
7. Use a fresh validator session. A required command that cannot run is a failed validation, not a pass.
8. Update the item to `done` only after code, tests, docs, review, and validation pass.
9. Append one progress-log entry with the run ID, changed files, commands, results, and follow-up risks.

Use these status values:

- `todo`: Ready when dependencies are complete
- `in_progress`: Claimed by one factory run
- `blocked`: Waiting for a decision, dependency, or environment
- `done`: Implemented, independently validated, and documented
- `deferred`: Postponed with a recorded reason

Use these priorities:

- `P0`: Tenant isolation, unauthorized access, or indexed-data corruption
- `P1`: Provenance, retrieval trust, governance, or production reliability
- `P2`: Knowledge discovery, graph transparency, or operational improvement

## Completion gate for every item

An item is complete only when all applicable checks pass:

- Every acceptance criterion has a test or deterministic inspection.
- The focused test failed for the expected reason before implementation.
- The focused tests pass after implementation.
- Related backend or frontend regression tests pass.
- Cross-tenant and cross-project negative tests pass for scoped behavior.
- Lints and type checks pass for touched files.
- API, schema, security, and operational docs match the implementation.
- A fresh validator records `Verdict: PASS`.
- `HANDOFF.md` points to the next ready item at a stable stopping point.

Do not combine backlog items because they touch adjacent code. Create a follow-up item when implementation exposes new scope.

## Product and architecture invariants

Every implementation must preserve these rules:

- PostgreSQL remains canonical for users, tenants, sessions, approvals, and governance records.
- Qdrant remains the citation and retrievable-evidence authority.
- Neo4j remains a rebuildable incident projection.
- Every search, graph query, source read, and write enforces tenant scope.
- Project scope is validated against its tenant before data is read or written.
- Synthesis cannot cite evidence that retrieval did not return.
- Human approval remains required before a chat resolution becomes incident memory.
- External systems remain authoritative for authored pages, tickets, source code, and conversations.

## Dependency order

Work can proceed in these waves:

- **Wave 0, access and data integrity**: EKR-001 through EKR-005
- **Wave 1, provenance and durable memory**: EKR-006 through EKR-008
- **Wave 2, knowledge discovery**: EKR-009 through EKR-013
- **Wave 3, enterprise governance**: EKR-014 through EKR-017
- **Wave 4, production operations**: EKR-018 through EKR-020 and existing stability items
- **Incident recall track**: EKR-021 through EKR-032. Follow the explicit dependencies below. Evaluation work can start before the operations wave.

Items within a wave may run in parallel when their target files do not overlap.

## Task index

- [x] EKR-001: Block self-enrollment into existing tenants
- [ ] EKR-002: Enforce tenant and project binding on every scoped write
- [ ] EKR-003: Bind chat attachments to owner and scope
- [x] EKR-004: Separate connector delta sync from snapshot reconciliation
- [x] EKR-005: Add repository-qualified source identity
- [x] EKR-006: Persist citation chunk identity end to end
- [ ] EKR-007: Remove unsupported citation fallbacks
- [ ] EKR-008: Add a durable incident-memory projection outbox
- [ ] EKR-009: Add a tenant-safe evidence search API
- [ ] EKR-010: Build the search and evidence explorer UI
- [ ] EKR-011: Add incident-memory lifecycle APIs
- [ ] EKR-012: Build the incident-memory library UI
- [ ] EKR-013: Expose incident relationships and temporal context
- [ ] EKR-014: Define project-level authorization
- [ ] EKR-015: Enforce project-level authorization
- [ ] EKR-016: Add a durable governance audit ledger
- [ ] EKR-017: Add retention and deletion workflows
- [ ] EKR-018: Make deployment verification consume readiness
- [ ] EKR-019: Make Alembic the production schema owner
- [ ] EKR-020: Add off-host backup and restore validation
- [x] [EKR-021: Wait for Apex ingestion to finish](#ekr-021-wait-for-apex-ingestion-to-finish)
- [x] [EKR-022: Measure recurrence and misleading matches](#ekr-022-measure-recurrence-and-misleading-matches)
- [ ] [EKR-023: Prove approved memory survives a new session](#ekr-023-prove-approved-memory-survives-a-new-session)
- [ ] [EKR-024: Preserve incident matching signals at approval](#ekr-024-preserve-incident-matching-signals-at-approval)
- [ ] [EKR-025: Rank older matching resolutions above recent lookalikes](#ekr-025-rank-older-matching-resolutions-above-recent-lookalikes)
- [ ] [EKR-026: Trace recurrence through intervening changes](#ekr-026-trace-recurrence-through-intervening-changes)
- [ ] [EKR-027: Separate approved steps from observed outcomes](#ekr-027-separate-approved-steps-from-observed-outcomes)
- [ ] [EKR-028: Check whether a previous fix still applies](#ekr-028-check-whether-a-previous-fix-still-applies)
- [ ] [EKR-029: Abstain when scoped evidence is unrelated](#ekr-029-abstain-when-scoped-evidence-is-unrelated)
- [ ] [EKR-030: Turn reviewed resolutions into regression cases](#ekr-030-turn-reviewed-resolutions-into-regression-cases)
- [ ] [EKR-031: Compare retrieval settings on the same cases](#ekr-031-compare-retrieval-settings-on-the-same-cases)
- [ ] [EKR-032: Verify the incident recall release candidate](#ekr-032-verify-the-incident-recall-release-candidate)
- [ ] [EKR-033: Task-scoped automatic conversation memory](#ekr-033-task-scoped-automatic-conversation-memory)

## Wave 0: Access and data integrity

### EKR-001: Block self-enrollment into existing tenants

- Priority: `P0`
- Status: `done` (validated 2026-12-19, see progress log)
- Claim: `20261109-ekr-001`
- Dependencies: none
- Primary targets:
  - `backend/app/api/auth.py`
  - `backend/app/security/membership.py`
  - `backend/tests/test_api_auth.py`
- Problem: Registration joins a new user to an existing tenant when `tenant_name` matches. A person who knows the name can gain member access without an invitation.
- Implement:
  - Keep self-service creation for a new tenant.
  - Reject registration against an existing tenant.
  - Do not create a user or membership when the tenant already exists.
  - Keep invitation and enterprise provisioning out of this slice.
- Acceptance criteria:
  - New tenant registration creates one tenant, one user, and an admin membership.
  - Existing tenant registration returns a stable conflict response.
  - Existing tenant registration creates no user or membership.
  - Duplicate email and invalid payload behavior remain unchanged.
- Required verification:

```bash
cd backend
pytest tests/test_api_auth.py -q
pytest tests/test_api_auth.py -k "register" -q
```

- Docs:
  - Update `docs/OIDC_SSO.md` or the active authentication domain doc.
  - Record the enrollment decision in `docs/engineering/issues.md`.
- Out of scope: Invitations, Security Assertion Markup Language, System for Cross-domain Identity Management, and group provisioning

### EKR-002: Enforce tenant and project binding on every scoped write

- Priority: `P0`
- Status: `todo`
- Claim: unclaimed
- Dependencies: none
- Primary targets:
  - `backend/app/security/query_scope.py`
  - `backend/app/api/ingest.py`
  - `backend/app/api/sessions.py`
  - `backend/app/api/connectors.py`
  - `backend/app/api/chat.py`
  - `backend/tests/test_scope_integrity.py`
- Problem: Several write paths accept a project or session without proving that it matches the request tenant and project.
- Implement:
  - Extract one reusable tenant-project validation function.
  - Apply it to document, video, email, source-code, and text ingestion.
  - Apply it to session creation and connector creation.
  - Require a scoped chat request to match the selected session tenant and project.
  - Recheck resource scope inside background jobs.
  - Replace the six duplicate project validators (`query_scope`, `text_job`, `api_keys`, `briefings`, `local_health`, `tenants`) with the shared function.
  - Add the missing role check to `POST /api/ingest/source-code-git` and the role recheck to the connector OAuth callback.
  - Stop syncers from writing to `project_id=0` when a connector instance has no project.
  - Recheck ownership at the start of document ingest, reindex, connector sync, KG extraction, and context-graph projection tasks.
- Decision (2026-11-16): a project that belongs to another tenant returns `404`, so project IDs from other tenants are not disclosed.
- Acceptance criteria:
  - A project from another tenant returns `404` before storage, database, vector, or provider writes.
  - A user who belongs to two tenants cannot save tenant A evidence into a tenant B session.
  - Valid tenant-project requests keep their current behavior.
  - Background jobs reject queued resources whose current ownership does not match the queued scope.
- Required verification:

```bash
cd backend
pytest tests/test_scope_integrity.py -q
pytest tests/test_api_ingest.py tests/test_api_sessions.py tests/test_api_connectors.py -q
```

- Docs:
  - Update the tenant-isolation section in `AGENTS.md`.
  - Add the shared validation invariant to `docs/engineering/issues.md`.
- Out of scope: Project-level membership and access-control lists, covered by EKR-014 and EKR-015

### EKR-003: Bind chat attachments to owner and scope

- Priority: `P0`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-002
- Primary targets:
  - `backend/app/api/chat.py`
  - `backend/app/agents/attachments.py`
  - `backend/app/models/db.py`
  - `backend/alembic/versions`
  - `backend/tests/test_chat_attachments.py`
- Problem: Attachment processing resolves a client-provided URL to a tenant storage path without proving that the attachment belongs to the current user, session, and request scope.
- Implement:
  - Add a persisted attachment record with owner, tenant, project, storage key, content type, size, and lifecycle timestamps.
  - Accept an attachment ID in chat requests. Do not authorize from a client-provided storage URL.
  - Validate owner, tenant, project, and session before reading content.
  - Remove attachment files when their owning session is deleted.
  - Store files under a server-generated key. Add `resolve()` plus containment guards to the serve and process paths; `{filename:path}` accepts `..` today.
  - Today `agents/attachments.py` reads the tenant ID from the URL and never compares it to the request tenant. That cross-tenant read is the primary bug.
- Decision (2026-11-16): messages that stored only attachment URLs still render in history but are refused as new chat input. No backfill.
- Acceptance criteria:
  - The uploader can use an attachment in its matching scoped session.
  - Another user, tenant, project, or session receives `404` or `403`.
  - A guessed attachment ID or forged URL cannot read a file.
  - Session deletion removes database attachment records and local files.
  - Migration upgrade and downgrade behavior is documented and tested.
- Required verification:

```bash
cd backend
pytest tests/test_chat_attachments.py -q
pytest tests/test_api_chat.py tests/test_api_sessions.py -q
alembic upgrade head
```

- Docs:
  - Update `docs/migrations.md`.
  - Record attachment ownership and deletion behavior in `docs/engineering/issues.md`.
- Out of scope: Malware scanning and content classification

### EKR-004: Separate connector delta sync from snapshot reconciliation

- Priority: `P0`
- Status: `done` (validated 2026-12-19 in `20261219-ekr-004`, see progress log)
- Claim: `20261116-ekr-004`
- Dependencies: none
- Primary targets:
  - `backend/app/connectors/syncers/base.py`
  - `backend/app/connectors/syncers/jira.py`
  - `backend/app/connectors/syncers/confluence.py`
  - `backend/tests/test_connector_delta_reconciliation.py`
- Problem: Jira and Confluence use an updated-since cursor, then delete every ledger item not returned by that partial query.
- Implement:
  - Distinguish a complete snapshot from a delta result in the sync contract.
  - Reconcile unseen items only after a complete, successful snapshot.
  - Keep unchanged ledger items during delta runs.
  - Do not advance the cursor after a partial provider failure.
  - Process explicit provider tombstones when available.
  - Reconcile only the scopes that succeeded, by `source_name` prefix (`PROJECT/` for Jira, `SPACE/` for Confluence).
  - Touch the ledger row when `_ingest_if_changed` skips empty text, so the item is not treated as deleted.
  - Fail the Jira issue when its comment fetch fails instead of ingesting it without comments.
  - Apply the same contract to Azure DevOps and OneNote, which call `_reconcile_deletes`.
- Decisions (2026-11-16):
  - Keep one cursor per Jira project or Confluence space. Save it only when that scope succeeds.
  - Reconcile upstream deletions with a periodic complete snapshot, configurable per connector instance.
- Acceptance criteria:
  - A second delta run with one changed item keeps all unchanged indexed items.
  - A complete snapshot removes an upstream-deleted item.
  - A failed project or page fetch performs no reconciliation and does not advance the cursor.
  - Jira and Confluence follow the same base contract.
- Required verification:

```bash
cd backend
pytest tests/test_connector_delta_reconciliation.py tests/test_connector_delta.py -q
pytest tests/test_connectors_syncers.py tests/test_m365_syncers.py tests/test_sharepoint_syncer.py -q
```

Jira and Confluence syncer tests live in `test_connector_delta_reconciliation.py` (parametrized), not in separate files.

- Docs:
  - Update `docs/CONNECTOR_EXTENSION.md` with snapshot, delta, tombstone, and cursor semantics.
  - Record the data-loss failure mode in `docs/engineering/issues.md`.
- Out of scope: Provider webhook expansion

### EKR-005: Add repository-qualified source identity

- Priority: `P0`
- Status: `done` (validated 2026-12-14, see progress log)
- Claim: `20261214-ekr-005`
- Dependencies: none
- Primary targets:
  - `backend/app/ingestion/source_code.py`
  - `backend/app/indexing/fingerprint.py`
  - `backend/app/indexing/versioned_upsert.py`
  - `backend/app/vectordb/delete.py`
  - `backend/tests/test_source_identity.py`
- Problem: Source-code point identity and stale-revision deletion use the relative path but omit the repository. Two repositories containing the same path can overwrite each other.
- Implement:
  - Add a stable `source_id` distinct from the display `source_name`.
  - Build source-code identity from provider, repository identity, and relative path.
  - Use `source_id` for point IDs, revisions, deletion, connector ledger identity, and graph projection identity.
  - Preserve readable citation names and repository metadata.
  - Provide a reindex or cleanup path for legacy source-code points.
  - Name the payload field `source_key` in code. `source_id` already names graph edge endpoints in `backend/app/context_graph`.
  - Fix synthesis to read the top-level payload `repo`. Source-code citations return `repo=None` today.
  - Make `_derive_repo_name` in `backend/app/api/ingest.py` owner-qualified. The last URL segment collides across organizations.
- Acceptance criteria:
  - Two repositories can index the same relative path without collision.
  - Updating one repository does not delete or replace the other repository’s points.
  - Re-ingesting one source keeps deterministic point IDs.
  - Citations retain repository and file-path fields.
  - The legacy cleanup or reindex path is idempotent.
- Required verification:

```bash
cd backend
pytest tests/test_source_identity.py -q
pytest tests/test_source_code_ingestion.py tests/test_indexing_versioned.py -q
```

- Docs:
  - Update `docs/CONNECTOR_EXTENSION.md`.
  - Update `docs/EMBEDDING_OPS.md` with the required reindex step.
- Out of scope: Renaming repositories while preserving identity, unless the provider exposes an immutable repository ID

## Wave 1: Provenance and durable memory

### EKR-006: Persist citation chunk identity end to end

- Priority: `P1`
- Status: `done` (2026-12-14, see progress log)
- Claim: `20261214-ekr-006`
- Dependencies: EKR-005
- Primary targets:
  - `backend/app/agents/synthesis.py`
  - `backend/app/api/chat.py`
  - `backend/app/api/incident_memory.py`
  - `backend/app/models/schemas.py`
  - `frontend/src/types`
  - `backend/tests/test_session_resolution_memory.py`
- Problem: Display citations omit the retrieved chunk ID, and persisted chat traces do not retain the complete evidence ID set. Resolution drafts can lose graph-linkable provenance.
- Implement:
  - Include an immutable chunk ID in backend citation objects.
  - Persist the cited and retrieved evidence IDs in the assistant trace.
  - Keep the ID available to incident-memory drafting and approval.
  - Do not render internal IDs as primary UI labels.
- Acceptance criteria:
  - A persisted assistant message retains every cited chunk ID.
  - A resolution draft built from a real chat response contains the same cited evidence IDs.
  - Unknown model-supplied IDs remain rejected.
  - Generic and scoped chat preserve tenant metadata and evidence identity.
- Required verification:

```bash
cd backend
pytest tests/test_session_resolution_memory.py tests/test_synthesis_streaming.py tests/test_api_chat.py -q
cd ../frontend
npm run test -- src/lib/chat-stream-client.test.ts
npx tsc --noEmit --pretty false --incremental false
```

- Docs:
  - Update `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`.
  - Update the citation contract in `AGENTS.md`.
- Out of scope: Claim-level citation entailment, covered by EKR-007

### EKR-007: Remove unsupported citation fallbacks

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-006
- Primary targets:
  - `backend/app/agents/synthesis.py`
  - `backend/app/agents/verify.py`
  - `backend/app/eval/metrics.py`
  - `backend/data/golden_eval_cases.json`
  - `backend/tests/test_synthesis_grounding.py`
- Problem: Parse fallback and no-citation fallback can attach top retrieved chunks without proving that they support the answer.
- Implement:
  - Remove automatic citation attachment when the model returns no valid citation IDs.
  - Return insufficient evidence or use the existing bounded retry path when citations are required.
  - Stop assigning confidence from answer length.
  - Add deterministic evaluation for citation validity, citation presence, and unsupported-answer abstention.
- Acceptance criteria:
  - A substantive answer with no valid citation IDs does not receive synthetic citations.
  - Unknown citation IDs are rejected and cannot satisfy the citation requirement.
  - Insufficient evidence produces an abstention with zero or explicitly low confidence.
  - Existing cited answers retain their source cards.
  - Golden evaluation reports citation-validity and abstention results.
- Required verification:

```bash
cd backend
pytest tests/test_synthesis_grounding.py tests/test_synthesis_streaming.py -q
python scripts/run_golden_eval.py --help
```

- Docs:
  - Update `docs/RAG_TUNING.md`.
  - Record the confidence contract in `docs/engineering/issues.md`.
- Out of scope: Statistical confidence calibration from production feedback

### EKR-008: Add a durable incident-memory projection outbox

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-006
- Primary targets:
  - `backend/app/api/incident_memory.py`
  - `backend/app/models/db.py`
  - `backend/app/background/tasks`
  - `backend/alembic/versions`
  - `backend/tests/test_incident_projection_outbox.py`
- Problem: Approval commits PostgreSQL before Qdrant and Neo4j projection. A vector failure can leave an approved resolution marked resolved but absent from memory.
- Implement:
  - Write the approved resolution and an outbox record in one PostgreSQL transaction.
  - Process the outbox with an idempotent background task.
  - Record pending, running, indexed, and failed states with attempt count and last error.
  - Set `session.in_memory` only after the Qdrant write succeeds.
  - Keep Neo4j projection retryable and rebuildable.
- Acceptance criteria:
  - Approval returns a pending projection state without claiming that indexing succeeded.
  - Qdrant failure leaves a retryable outbox record.
  - Retrying the same record creates no duplicate resolution or vector identity.
  - Successful processing marks the session in memory.
  - Operators can inspect failed projection state without reading logs.
- Required verification:

```bash
cd backend
pytest tests/test_incident_projection_outbox.py tests/test_session_resolution_memory.py -q
alembic upgrade head
```

- Docs:
  - Update `docs/migrations.md`.
  - Update `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`.
  - Add retry and recovery steps to the relevant operations doc.
- Out of scope: Distributed transactions across PostgreSQL, Qdrant, and Neo4j

## Wave 2: Knowledge discovery

### EKR-009: Add a tenant-safe evidence search API

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-002, EKR-005
- Primary targets:
  - `backend/app/api/search.py`
  - `backend/app/main.py`
  - `backend/app/models/schemas.py`
  - `backend/app/vectordb/search.py`
  - `backend/tests/test_search_api.py`
- Problem: The web application has no dedicated evidence-search contract. Users must ask chat or use MCP.
- Implement:
  - Add `GET /api/search` for retrieved evidence without synthesis.
  - Require scoped tenant access. Support optional project, source type, source name, actor, and updated-time filters.
  - Return score, snippet, source identity, source URL, tenant/project labels, timestamps, and citation metadata.
  - Add bounded pagination with a stable contract.
- Acceptance criteria:
  - Scoped search returns only authorized tenant and project evidence.
  - Cross-tenant and foreign-project requests fail closed.
  - Filters combine without widening scope.
  - Empty results return a valid empty page.
  - Result count and page size have configured upper bounds.
- Required verification:

```bash
cd backend
pytest tests/test_search_api.py -q
pytest tests/test_vector_search.py -q
```

- Docs:
  - Add the endpoint contract to `docs/API.md`.
  - Update the API domain documentation.
- Out of scope: LLM synthesis and web search

### EKR-010: Build the search and evidence explorer UI

- Priority: `P2`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-009
- Primary targets:
  - `frontend/src/components/layout/sidebar.tsx`
  - `frontend/src/app/dashboard/search/page.tsx`
  - `frontend/src/lib/api-client.ts`
  - `frontend/src/app/dashboard/search/page.test.tsx`
  - `frontend/e2e`
- Problem: The visible Search button has no behavior. The documents page lists ingestion jobs rather than searchable evidence.
- Implement:
  - Route Search to `/dashboard/search`.
  - Add query, project, source-type, and updated-time filters.
  - Render source, snippet, relevance, freshness, tenant/project, and open-source actions.
  - Preserve the current tenant/project context.
  - Provide loading, empty, error, and pagination states.
- Acceptance criteria:
  - Search submits through the authenticated API client.
  - Filter changes never remove tenant or project scope.
  - Result links use the existing protected source routes.
  - Keyboard navigation and accessible labels cover the primary flow.
  - The inactive sidebar button no longer exists.
- Required verification:

```bash
cd frontend
npm run test -- src/app/dashboard/search/page.test.tsx src/lib/api-client.auth.test.ts
npx tsc --noEmit --pretty false --incremental false
npm run build
```

- Conditional verification:

```bash
cd frontend
npm run test:e2e -- --grep "evidence search"
```

- Docs:
  - Update `AGENTS.md` frontend navigation notes.
- Out of scope: Page authoring and saved search alerts

### EKR-011: Add incident-memory lifecycle APIs

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-008
- Primary targets:
  - `backend/app/models/db.py`
  - `backend/app/api/incident_memory.py`
  - `backend/alembic/versions`
  - `backend/tests/test_incident_memory_lifecycle.py`
- Problem: Approved resolutions have no explicit active, superseded, archived, or rejected lifecycle.
- Implement:
  - Add lifecycle status, version, supersedes ID, archived metadata, and change reason.
  - Add list, detail, supersede, and archive endpoints.
  - Restrict lifecycle changes to curator or admin.
  - Remove archived resolutions from default retrieval while retaining audit history.
- Acceptance criteria:
  - List and detail endpoints enforce tenant and project scope.
  - Superseding creates a new version and closes the older active version.
  - Archiving removes the resolution from default retrieval.
  - Historical records remain available to authorized governance views.
  - Concurrent lifecycle updates fail with a conflict instead of silently overwriting.
- Required verification:

```bash
cd backend
pytest tests/test_incident_memory_lifecycle.py -q
pytest tests/test_session_resolution_memory.py -q
alembic upgrade head
```

- Docs:
  - Update `docs/migrations.md`.
  - Update `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`.
- Out of scope: Editing source-system tickets

### EKR-012: Build the incident-memory library UI

- Priority: `P2`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-011
- Primary targets:
  - `frontend/src/app/dashboard/memory/page.tsx`
  - `frontend/src/components/layout/sidebar.tsx`
  - `frontend/src/lib/api-client.ts`
  - `frontend/src/app/dashboard/memory/page.test.tsx`
- Problem: Approved resolutions are retrievable through chat but lack a dedicated curation and inspection surface.
- Implement:
  - Add an Incident Memory page with list, filters, detail, evidence, approver, lifecycle, and version history.
  - Add curator actions for supersede and archive.
  - Show projection status from EKR-008.
- Acceptance criteria:
  - Members can view authorized active memory.
  - Curator actions appear only for authorized roles.
  - Evidence links and citations preserve tenant/project context.
  - Pending or failed projection state is visible.
  - Lifecycle mutations update the page without losing filters.
- Required verification:

```bash
cd frontend
npm run test -- src/app/dashboard/memory/page.test.tsx
npx tsc --noEmit --pretty false --incremental false
npm run build
```

- Docs:
  - Update the frontend navigation notes in `AGENTS.md`.
- Out of scope: Replacing Jira or Azure DevOps incident records

### EKR-013: Expose incident relationships and temporal context

- Priority: `P2`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-006, EKR-011
- Primary targets:
  - `docs/architecture/ADR-0004-context-graph-projection.md`
  - `backend/app/context_graph/search.py`
  - `backend/app/api/incident_memory.py`
  - `frontend/src/components/chat`
  - `backend/tests/test_context_graph_api.py`
  - `frontend/src/components/chat/context-relationships.test.tsx`
- Problem: The graph improves retrieval, but users see only a linked-result count. The `as_of` capability is not available through a supported product contract.
- Implement:
  - Amend ADR-0004 before adding a product-facing relationship view.
  - Add an incident-scoped relationship endpoint. Do not expose arbitrary Cypher.
  - Return typed nodes, typed edges, authority, validity interval, provenance chunk ID, and current status.
  - Support an optional bounded `as_of` timestamp.
  - Add a relationship panel from chat citations and incident-memory detail.
- Acceptance criteria:
  - Every graph response enforces tenant and project scope.
  - A foreign seed returns no graph data.
  - `as_of` excludes relationships outside their validity interval.
  - The UI distinguishes current, historical, approved, and connector-derived relationships.
  - Every evidence relationship links back to Qdrant-backed citation data.
- Required verification:

```bash
cd backend
pytest tests/test_context_graph_api.py tests/test_context_graph_store.py -q
cd ../frontend
npm run test -- src/components/chat/context-relationships.test.tsx
npx tsc --noEmit --pretty false --incremental false
```

- Docs:
  - Update ADR-0004 and `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`.
- Out of scope: Global business graph, model-generated Cypher, graph editing, and Neo4j as a citation source

## Wave 3: Enterprise governance

### EKR-014: Define project-level authorization

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-002
- Primary targets:
  - `docs/architecture`
  - `docs/PROBLEM_STATEMENT.md`
  - `docs/engineering/issues.md`
- Problem: Tenant membership currently grants access to every project in that tenant. Enterprise customer and business-unit separation needs an explicit project authorization model.
- Implement:
  - Write an ADR that defines project membership, project roles, inherited tenant-admin access, API-key scope, connector ownership, and background-job checks.
  - Define migration behavior for existing memberships.
  - Define `403` and `404` behavior without leaking project existence.
  - Produce acceptance criteria and a rollout plan for EKR-015.
- Acceptance criteria:
  - The ADR names the canonical authorization records and evaluation order.
  - The ADR covers JWT, API key, MCP, chat, documents, connectors, briefings, automations, graph, and background jobs.
  - Existing tenant admins retain a documented recovery path.
  - No production authorization code changes in this task.
- Required verification:

```bash
python scripts/factory/check_gate.py --run-id <run_id> --phase validate
git diff --check
```

- Docs:
  - The ADR is the deliverable.
- Out of scope: Production authorization code

### EKR-015: Enforce project-level authorization

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-014
- Primary targets:
  - `backend/app/models/db.py`
  - `backend/app/security`
  - `backend/app/api`
  - `backend/app/mcp`
  - `backend/alembic/versions`
  - `backend/tests/test_project_authorization.py`
- Problem: Project IDs organize evidence but do not form an authorization boundary.
- Implement:
  - Implement the accepted EKR-014 ADR.
  - Centralize project authorization in one dependency or service.
  - Recheck authorization in background tasks.
  - Apply the same policy to JWT, API key, MCP, documents, chat, connectors, briefings, automations, and graph queries.
- Acceptance criteria:
  - A tenant member sees only assigned projects.
  - Tenant admins follow the ADR’s documented inheritance rule.
  - Project-scoped API keys cannot access sibling projects.
  - Removing membership blocks new reads and background writes.
  - Cross-project tests cover every scoped surface named in the ADR.
- Required verification:

```bash
cd backend
pytest tests/test_project_authorization.py -q
pytest tests/test_tenant_isolation.py tests/test_api_keys.py tests/test_mcp_auth.py -q
alembic upgrade head
```

- Docs:
  - Update `docs/migrations.md`, `AGENTS.md`, and the accepted authorization ADR.
- Out of scope: Attribute-based policies beyond the accepted ADR

### EKR-016: Add a durable governance audit ledger

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-002
- Primary targets:
  - `backend/app/models/db.py`
  - `backend/app/audit`
  - `backend/app/api`
  - `backend/alembic/versions`
  - `backend/tests/test_audit_ledger.py`
- Problem: Structured logs record requests, but governance-sensitive actions do not create a durable actor, action, target, and outcome record.
- Implement:
  - Add an append-only audit event model and writer.
  - Record tenant membership and role changes, API-key lifecycle, connector mutations, ingestion deletion, automation approval, incident-memory lifecycle, and governance reads.
  - Store actor, action, target type and ID, tenant/project, timestamp, outcome, request ID, and bounded metadata.
  - Prevent secrets, tokens, full prompts, and document content from entering audit metadata.
  - Add a tenant-admin query endpoint with bounded pagination.
- Acceptance criteria:
  - Every named sensitive action writes one audit event on success and one on denied or failed mutation where practical.
  - Audit writes cannot leak provider credentials or API-key secrets.
  - Tenant admins cannot query another tenant’s events.
  - Application code cannot update or delete audit rows through the normal service.
- Required verification:

```bash
cd backend
pytest tests/test_audit_ledger.py -q
pytest tests/test_api_keys.py tests/test_api_connectors.py tests/test_api_rbac.py -q
alembic upgrade head
```

- Docs:
  - Create or update the audit operations and retention documentation.
  - Update `docs/migrations.md`.
- Out of scope: External security information and event management export

### EKR-017: Add retention and deletion workflows

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-008, EKR-011, EKR-016
- Primary targets:
  - `backend/app/governance`
  - `backend/app/storage`
  - `backend/app/vectordb`
  - `backend/app/context_graph`
  - `backend/app/api/sessions.py`
  - `backend/app/api/connectors.py`
  - `backend/tests/test_governed_deletion.py`
- Problem: Session, connector, indexed evidence, attachment, incident-memory, and graph deletion do not share one governed lifecycle.
- Implement:
  - Define retention policy records and legal-hold behavior.
  - Add idempotent deletion jobs across PostgreSQL, Qdrant, Neo4j projection, and local storage.
  - Revoke provider credentials where the provider supports revocation.
  - Record deletion progress and terminal failures.
  - Write audit events for request, hold, execution, failure, and completion.
- Acceptance criteria:
  - Session deletion removes messages and attachments.
  - Connector deletion removes indexed connector content and closes graph facts.
  - Archived incident memory follows the configured retention policy.
  - Legal hold blocks deletion and records the denied action.
  - Retrying a partial deletion completes remaining stores without corrupting completed work.
- Required verification:

```bash
cd backend
pytest tests/test_governed_deletion.py -q
pytest tests/test_api_sessions.py tests/test_api_connectors.py tests/test_context_graph_store.py -q
```

- Docs:
  - Add a retention and deletion operations guide.
  - Update `docs/CONNECTOR_EXTENSION.md` and `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`.
- Out of scope: Legal advice and provider-specific guarantees that cannot be verified

## Wave 4: Production operations

### EKR-018: Make deployment verification consume readiness

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: none
- Primary targets:
  - `docker-compose.prod.yml`
  - `scripts/verify-prod.sh`
  - `scripts/deploy-prod.sh`
  - `backend/tests/test_deployment_contract.py`
- Problem: Deployment health checks consume `/health` process liveness. Required dependency or production-configuration failures may not stop promotion.
- Implement:
  - Use `/health/ready` for deployment promotion and traffic readiness.
  - Keep `/health/live` for process restart decisions.
  - Run readiness verification whether Neo4j is enabled or disabled.
  - Add a deterministic deployment-contract test.
- Acceptance criteria:
  - Postgres, Qdrant, required Redis, or insecure production config failure blocks verification.
  - Disabled optional Neo4j does not block readiness.
  - Enabled unavailable Neo4j blocks readiness while chat remains fail-soft after startup.
  - Restart checks do not restart a healthy process because a dependency is unavailable.
- Required verification:

```bash
cd backend
pytest tests/test_health.py tests/test_deployment_contract.py -q
cd ..
bash -n scripts/verify-prod.sh scripts/deploy-prod.sh
```

- Docs:
  - Update `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`.
- Out of scope: Multi-region traffic routing

### EKR-019: Make Alembic the production schema owner

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: none
- Primary targets:
  - `backend/app/models/db.py`
  - `backend/alembic`
  - `scripts/run-prod-service.sh`
  - `.github/workflows/ci.yml`
  - `backend/tests/test_migrations.py`
- Problem: Production startup runs runtime schema creation and patch functions before Alembic. Two mechanisms own schema mutation.
- Implement:
  - Move remaining production schema changes into Alembic revisions.
  - Limit `create_all()` and `_ensure_*` compatibility paths to explicit local or test bootstrap.
  - Fail production startup when the database revision does not match the required head.
  - Add fresh-database and previous-head upgrade tests.
- Acceptance criteria:
  - Production startup performs no unversioned schema mutation.
  - A fresh PostgreSQL database migrates to head.
  - A supported previous revision upgrades to head.
  - Startup reports a clear error for an outdated or divergent revision.
  - Local test bootstrap behavior remains documented.
- Required verification:

```bash
cd backend
pytest tests/test_migrations.py -q
alembic upgrade head
alembic current
```

- Docs:
  - Update `docs/migrations.md` and `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`.
- Out of scope: Automatic downgrade during application rollback

### EKR-020: Add off-host backup and restore validation

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-019
- Primary targets:
  - `scripts/backup-prod.sh`
  - `scripts/restore-prod.sh`
  - `scripts/verify-prod.sh`
  - `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`
  - `backend/tests/test_backup_contract.py`
- Problem: Default backups live on the production host, and PostgreSQL, Qdrant, and uploads are captured at different logical times.
- Implement:
  - Support an encrypted off-host backup destination.
  - Add a backup manifest with checksums, schema revision, collection identity, upload archive identity, and a shared backup watermark.
  - Add retention and failed-backup reporting.
  - Add a restore-drill command that targets a non-production environment and verifies readiness plus retrievable evidence.
- Acceptance criteria:
  - Backup fails if any required store or manifest step fails.
  - The manifest detects missing or modified artifacts.
  - Restore refuses an incompatible or incomplete backup.
  - A documented drill restores to another environment and verifies one PostgreSQL record, one Qdrant evidence item, and one stored source.
  - The default destination is not the production data disk.
- Required verification:

```bash
cd backend
pytest tests/test_backup_contract.py -q
cd ..
bash -n scripts/backup-prod.sh scripts/restore-prod.sh scripts/verify-prod.sh
```

- Manual verification:
  - Run the documented destructive restore drill only against an isolated non-production target.
  - Record the backup manifest ID and drill result in the validation report.
- Docs:
  - Update `docs/LOCAL_PRODUCTION_DEPLOYMENT.md`.
- Out of scope: Declaring recovery point or recovery time objectives without measured restore evidence

## Incident recall track

An on-call engineer needs to recover the right customer's previous resolution months later, explain what changed and verify whether the fix still applies. Use the [Apex scenario](eval/ENTERPRISE_MSP_DEMO.md) and [product boundary](PROBLEM_STATEMENT.md) as the contract.

### Pick the next issue

Keep EKR-001 through EKR-008 as the trust prerequisites. Validate the existing EKR-001 and EKR-004 runs. Follow the recorded P0 order for EKR-005, EKR-002 and EKR-003. EKR-011 owns resolution versions, EKR-013 owns the relationship view and EKR-014/015 own project authorization.

Start EKR-022 independently. Start EKR-021 once the current Apex harness edits are available and nobody else owns those files. The 2026-12-14 checkout already includes stricter source checks, `q7-cross-tenant-forbid`, `q8-recurrence` and local model tests. Check their presence in the target checkout. If missing, record the prerequisite and stop. Do not overwrite another agent's work or treat the August seven-query report as current proof.

Use this pickup request for the first independent slice:

```text
/factory-run Implement EKR-022 only from docs/ENTERPRISE_KNOWLEDGE_READINESS_BACKLOG.md. Check dependencies and file ownership, claim the issue, map each AC to a test and stop for plan confirmation. Require independent proof before closing.
```

### Proof required for each issue

Use [the factory phase order](../.cursor/commands/factory-run.md) and the [completion gate](#completion-gate-for-every-item). Run issue commands from `backend/` with its virtual environment active. Paths under `app/`, `scripts/` and `tests/` in this track refer to `backend/` unless stated otherwise. Create the named new tests before the implementation. Commands for new scripts describe the interface the issue must deliver.

1. **Plan:** Assign each acceptance criterion (AC) a required row in `validation-contract.md`. Use `Criterion ID`, `Command`, `Required` and `Expected result` columns. Use IDs such as `EKR-022-AC1` and `Required: yes` values. Map each row to a specific test node or deterministic check. Add separate required rows for regressions and live checks. Record human confirmation before coding.
2. **Reproduce:** Save the failing assertion and command output in `.cursor/factory-runs/<run_id>/proof/red/`. A missing dependency or broken environment does not reproduce a behavior defect. For existing behavior, record the baseline and a negative control that the new test rejects.
3. **Implement and review:** Save the passing output in `proof/green/`. Record the revision, working-tree changes, fixture version, model, effective flags and any skipped checks. Update the named docs. Keep tests synthetic. Never attach credentials, private conversations, connection strings or customer data.
4. **Validate:** A fresh validator reruns each required command against the same change and writes separate `proof/validator/` artifacts. Set `PROOF_DIR` to a new absolute directory under the current role's proof folder before running artifact commands. Use only isolated development services on `:8100` and disposable stores. Never use the daily instance. Record the actual output, exit code, test counts and artifact path per AC. A skip, missing file, empty run or unavailable service cannot satisfy a required check.
5. **Close:** The validator writes `validation-report.md` with one standalone line per required ID in the format `EKR-022-AC1: exit=0` using the actual ID and exit code. Include expected versus observed results, proof paths and `Verdict: PASS` only if all required checks pass. From the repository root run `python scripts/factory/check_gate.py --run-id "$RUN_ID" --phase handoff` with the claimed run ID. Require exit 0 and inspect the artifacts. The gate checks report syntax and exit codes, not artifact contents.
6. **Publish proof:** Append the [validation record](#independent-validation-record) with a durable, sanitized per-AC summary and a link to the proof bundle or attached review artifacts. Include a reproducible command for each result. Keep raw run folders local. Mark `blocked` with the failing AC and next action if evidence is missing. Mark `done` and tick the index only after independent validation and handoff.

### EKR-021: Wait for Apex ingestion to finish

- Priority: `P1`
- Status: `done` (validated 2026-12-14, see progress log)
- Claim: `20261214-ekr-021`
- Dependencies: none
- Problem: The runner sleeps for two seconds and counts a nonfailed HTTP 200 as success. A queued upload can leave the next query searching an incomplete index.
- Primary targets: `scripts/e2e_enterprise_msp.py`, `tests/test_enterprise_msp_scenario.py`, new `tests/test_apex_ingest_completion.py`.
- Plan:
  1. Reproduce a delayed job with a fake clock and scripted status responses.
  2. Reuse the authenticated `GET /api/ingest/status/{job_id}` contract. Bound polling with a deadline and record the last known status per fixture.
  3. Start chat only after all requested jobs complete. Keep explicit query-only and ingest-only modes. Preserve the existing final-answer and source checks.
- Acceptance criteria:
  - [x] AC1: Immediate completion and queued, running, completed sequences count once per manifest entry. No query starts early.
  - [x] AC2: A failed job, missing job ID on a pending response, denied status read, unknown state or timeout returns nonzero, records the reason and sends no chat requests.
  - [x] AC3: Query-only skips ingestion. Ingest-only waits for completion. Skipping both phases cannot pass.
  - [x] AC4: The isolated ingest report contains one completed result per manifest entry, with no omitted or duplicate entries.
- Required verification:

```bash
pytest -q tests/test_apex_ingest_completion.py
pytest -q tests/test_enterprise_msp_scenario.py tests/test_api_ingest_status_auth.py
python scripts/e2e_enterprise_msp.py --base-url http://127.0.0.1:8100 \
  --skip-queries --out "$PROOF_DIR/ingest.json"
```

- Proof: Attach the delayed and timed-out event sequences, chat call counts and manifest-to-report comparison. A successful HTTP response alone does not count.
- Docs: `docs/eval/ENTERPRISE_MSP_DEMO.md`.
- Out of scope: Changing production queues, scoring rules or model settings.

### EKR-022: Measure recurrence and misleading matches

- Priority: `P1`
- Status: `done` (validated 2026-12-14, see progress log)
- Claim: `20261214-ekr-022`
- Dependencies: none
- Problem: A correct source name does not prove that the answer identified the prior fix. A valid tenant match does not establish relevance.
- Primary targets: New `data/apex-msp-scenario/recall_cases.json`, `app/eval/incident_recall.py`, `tests/test_incident_recall_eval.py`. Keep the existing Apex runner independent.
- Plan:
  1. Define synthetic case IDs, scope, question, evaluation date, candidate evidence, expected prior IDs, required facts and their supporting sources, forbidden claims and expected disposition.
  2. Write paired correct and deliberately wrong responses for each case. Score ranked evidence, final answer, supporting citations, abstention and scope separately.
  3. Emit per-case reasons and denominators. Keep labels out of the query and indexed text. Use a fixed clock and run offline.
- Acceptance criteria:
  - [x] AC1: Cover a 12-month recurrence, same symptom with a different cause, different symptoms with one cause, changed configuration, approved but unexecuted work, no match, a sibling project and another tenant. Include at least one symptom-only query without ticket IDs.
  - [x] AC2: Report distinct expected incident IDs recovered in the top five divided by expected IDs. Repeated chunks cannot inflate recall. Exclude no-match cases from this denominator and score abstention separately.
  - [x] AC3: A correct answer with an unrelated citation, an incorrect answer with a correct source, a reversed fix sequence and a false success claim each fail the relevant check. A claim needs a matching fact and its assigned evidence. Do not describe pattern checks as semantic proof.
  - [x] AC4: Reject out-of-scope retrieved chunks even when the answer omits them. Reject missing scope, duplicate case IDs and empty suites. An unrelated in-scope suggestion fails relevance even when isolation passes.
- Required verification:

```bash
pytest -q tests/test_incident_recall_eval.py
pytest -q tests/test_rag_eval_metrics.py tests/test_eval_rag.py
```

- Proof: Attach the case inventory and machine-readable results for both controls per case. Show the reason each incorrect response failed and one hand-calculated multi-incident recall result.
- Docs: Add the case schema and metric definitions to `docs/eval/ENTERPRISE_MSP_DEMO.md`.
- Out of scope: Live models, changing production answers or loosening existing Apex expectations.

### EKR-023: Prove approved memory survives a new session

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-002, EKR-006, EKR-008, EKR-022
- Problem: Ingesting a ticket that says a resolution exists does not exercise human approval, indexing or later retrieval.
- Primary targets: New `tests/test_incident_memory_roundtrip.py`, existing `app/api/incident_memory.py`, `app/agents/retrieval.py` and the EKR-008 projection worker as integration boundaries.
- Plan:
  1. Seed scoped source evidence and a chat with a distinctive, synthetic resolution fact absent from the source ticket.
  2. Exercise draft, approval, projection and retrieval through the application. Use disposable stores, deterministic embeddings and a controlled model. Do not mock the approval, projection or search results.
  3. Ask from a new session without history or the previous issue ID. Repeat under a sibling project and another tenant.
- Acceptance criteria:
  - [ ] AC1: Drafting or marking resolved creates no searchable approved memory. A failed projection cannot report indexed status.
  - [ ] AC2: Retry and duplicate approval produce one canonical resolution and one retrievable identity. The new session recovers it in the top five with original evidence IDs.
  - [ ] AC3: The distinctive fact and its IDs never appear in foreign retrieval, citations or final answers. Test the same engineer with access to both tenants.
  - [ ] AC4: The same positive case passes with the optional graph disabled. Clearing the old chat context cannot remove the approved resolution.
- Required verification:

```bash
pytest -q tests/test_incident_memory_roundtrip.py
pytest -q tests/test_session_resolution_memory.py tests/test_incident_projection_outbox.py
```

- Proof: Save the state transitions, resolution and vector counts, ranked IDs, source IDs and negative-scope results. Include the failed projection and successful retry.
- Docs: `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`.
- Out of scope: Replacing the outbox, auto-approval or a new public endpoint.

### EKR-024: Preserve incident matching signals at approval

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-006, EKR-008, EKR-022
- Problem: Free-text summaries make it hard to match the same service, error and environment when the next engineer uses different words.
- Primary targets: New `app/agents/incident_signature.py`, `tests/test_incident_signature.py`; `app/api/incident_memory.py` and the EKR-008 projector.
- Plan:
  1. Define a versioned internal `incident_signature` from approved symptoms, environment and evidence-backed service, error, version and configuration fields.
  2. Normalize case and whitespace without losing error codes or version boundaries. Preserve supporting chunk IDs. Leave missing fields unknown.
  3. Use the same builder for approved chat and automation records. Project from the canonical summary and document replay for older records.
- Acceptance criteria:
  - [ ] AC1: Equivalent reordered inputs produce identical signals. Distinct error codes and versions remain distinguishable. Every populated signal traces to approved data.
  - [ ] AC2: Both approval paths and a projection retry produce the same signature for the same evidence. Legacy summaries still load and rebuild without duplicate vectors.
  - [ ] AC3: Equal signatures never merge incidents or change tenant, project, source identity, approval state or original citation text. Unapproved drafts stay out of the index.
- Required verification:

```bash
pytest -q tests/test_incident_signature.py
pytest -q tests/test_incident_memory.py tests/test_session_resolution_memory.py
pytest -q tests/test_incident_projection_outbox.py
```

- Proof: Attach normalized before/after examples, source mappings, a legacy replay and separate record counts for identical signals across scopes.
- Docs: `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`, `docs/EMBEDDING_OPS.md`.
- Out of scope: Model-generated categories, global clustering, ranking changes or new infrastructure.

### EKR-025: Rank older matching resolutions above recent lookalikes

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-011, EKR-022, EKR-024
- Problem: A flat boost for all resolved incidents cannot distinguish a matching error from a recent incident with similar wording.
- Primary targets: `app/agents/retrieval.py`, `app/agents/ranking.py`, `app/agents/rerank.py`, new `tests/test_incident_ranking.py`.
- Plan:
  1. Capture current candidate order and final order using EKR-022 fixtures. Test the existing recency and reranker paths separately.
  2. Compare scoped candidates against the query's explicit signals. Reward corroboration, account for conflicts and keep missing fields neutral. Use age only to break otherwise comparable matches.
  3. Preserve independent supporting evidence. Record deterministic match reasons in evaluation output. Check the final order after all ranking stages.
- Acceptance criteria:
  - [ ] AC1: The 12-month matching resolution outranks a recent wrong-cause case and remains in the final top five with recency both on and off.
  - [ ] AC2: A shared symptom alone cannot override contradictory error or environment evidence. The different-symptom case still recovers the supported prior cause.
  - [ ] AC3: Duplicate chunks cannot displace all other relevant incidents. Archived or superseded records cannot become current fixes. Ties and missing dates produce repeatable results.
  - [ ] AC4: No foreign candidate enters ranking. Non-incident queries retain the existing ranking path. No fixture ID or customer name appears in production rules.
- Required verification:

```bash
pytest -q tests/test_incident_ranking.py
pytest -q tests/test_ranking_controls.py tests/test_context_graph_retrieval.py
pytest -q tests/test_incident_recall_eval.py
```

- Proof: Save per-case candidate IDs, rank deltas, reasons, effective flags and recall before and after. Report missed candidates separately from ranking errors.
- Docs: `docs/RAG_TUNING.md`.
- Out of scope: Changing profile defaults, broadening retrieval scope or hard-coding a time-decay constant.

### EKR-026: Trace recurrence through intervening changes

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-006, EKR-022
- Problem: A list of similar tickets does not explain why the same failure returned after a restore.
- Primary targets: New `app/agents/incident_timeline.py`, `tests/test_incident_timeline.py`; `app/agents/evidence_conflicts.py`, `app/agents/synthesis.py`.
- Plan:
  1. Build a bounded sequence from retrieved incident references, change records, event dates and supporting chunk IDs. Separate event time from the last edit time.
  2. Label explicit parent links, changes and inferred similarities separately. Deduplicate repeated evidence and stop cycles. Ignore graph-only facts without retrieved evidence.
  3. Supply the sequence to existing root-cause synthesis. Keep the same evidence contract when graph enrichment is unavailable.
- Acceptance criteria:
  - [ ] AC1: The September case links HB-4412, the restore, HB-9104 and HB-9312 in event order. Cite the restore note for the reverted settings and HB-9312 for the missed canary.
  - [ ] AC2: Removing the restore note and other supporting passages prevents a definite restore-cause claim. A shared symptom or later edit alone cannot establish causation.
  - [ ] AC3: Unknown dates stay unknown. Conflicting evidence stays visible. A question limited to August cannot use September's result as evidence available in August.
  - [ ] AC4: Duplicate, cyclic, foreign and graph-only references add no unsupported events. Every stated event maps to a retrieved in-scope chunk.
- Required verification:

```bash
pytest -q tests/test_incident_timeline.py
pytest -q tests/test_evidence_conflicts.py tests/test_context_graph_recall.py
pytest -q tests/test_synthesis_streaming.py
```

- Proof: Attach the event-to-chunk mapping, the same case with evidence removed, an August cutoff and graph-disabled results.
- Docs: `docs/SOURCE_CONFLICTS.md`.
- Out of scope: EKR-013's graph endpoint or UI, unrestricted graph traversal and changes to source systems.

### EKR-027: Separate approved steps from observed outcomes

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-006, EKR-008, EKR-011
- Problem: Approval records agreement on a fix. It does not prove deployment, successful validation or recovery.
- Primary targets: `app/models/schemas.py`, `app/api/incident_memory.py`, the EKR-008 projector, new `tests/test_resolution_outcomes.py`.
- Plan:
  1. Specify optional outcome observations in the existing summary. Use `step`, `status`, `observed_at` and `evidence_chunk_ids`. Keep verification instructions separate.
  2. Validate the states `unknown`, `not_run`, `failed` and `verified`. Require cited observations for each concrete status. Use the existing approval and version rules.
  3. Preserve prior attempts and their sources through projection. Use `unknown` for legacy records without observation evidence.
- Acceptance criteria:
  - [ ] AC1: Approving an unexecuted plan cannot create a verified outcome. A missed canary stays `not_run`; silence stays `unknown`.
  - [ ] AC2: Failed and later successful attempts remain distinguishable with their dates and evidence. Superseding does not overwrite the historical version.
  - [ ] AC3: Reject invalid states and unsupported or foreign evidence before persistence. Test missing authentication, insufficient role, invalid input and wrong project using the existing API error contract.
  - [ ] AC4: Chat and automation approvals preserve observations through a retry and readback. Existing clients can omit the new field.
- Required verification:

```bash
pytest -q tests/test_resolution_outcomes.py
pytest -q tests/test_incident_memory_lifecycle.py tests/test_incident_memory.py
pytest -q tests/test_session_resolution_memory.py tests/test_incident_projection_outbox.py
```

- Proof: Save sanitized request, readback and projection examples for each state. Include rejection codes and unchanged record counts for rejected writes.
- Docs: `AGENTS.md` incident-memory contract and `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`.
- Out of scope: Executing checks, changing external tickets or approving model suggestions automatically.

### EKR-028: Check whether a previous fix still applies

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-007, EKR-025, EKR-026, EKR-027
- Problem: Repeating an old fix without checking its prerequisites can contradict the current environment.
- Primary targets: `app/agents/mode_nodes.py`, `app/agents/synthesis.py`, `app/agents/verify.py`, new `tests/test_fix_applicability.py`.
- Plan:
  1. Compare the prior fix's cited prerequisites with current version, configuration, intervening changes and outcomes. Represent the result internally as `applicable`, `conditional`, `incompatible` or `unknown`.
  2. Present the historical fix, current differences, next check, ordered steps, verification and rollback in the existing answer. Keep facts distinct from hypotheses.
  3. Check final streamed, persisted and mode-specific answers against the same evidence. Withhold unsupported steps rather than appending arbitrary sources.
- Acceptance criteria:
  - [ ] AC1: The Apex answer requires AA 7.2.4 before `MAX_CHANNELS=80`. It cites CAB-8821 for configuration, replay, verification and rollback. It never advises raising the cap on 7.1.9.
  - [ ] AC2: Report the missed canary as incomplete. Require `EOM-CANARY-4412`, depth at most 25, zero duplicates and `PEND_ACK` below 0.5% for the documented 30-minute window before reopening.
  - [ ] AC3: Missing version evidence prompts a targeted check. Contradictory or superseded guidance cannot become an unconditional recommendation. Failed mitigation is not presented as successful.
  - [ ] AC4: Final answer, saved history and mode output agree on order and completion status. Each actionable claim points to a supporting retrieved chunk. Removing that support removes or qualifies the claim.
- Required verification:

```bash
pytest -q tests/test_fix_applicability.py
pytest -q tests/test_mode_nodes.py tests/test_verify.py tests/test_synthesis_streaming.py
pytest -q tests/test_api_chat.py tests/test_synthesis_grounding.py
```

- Proof: Attach four disposition examples, the claim-to-source mapping and a comparison of final, saved and mode outputs. Include the missing-evidence control.
- Docs: `docs/AGENT_MODES.md`, `docs/eval/ENTERPRISE_MSP_DEMO.md`.
- Out of scope: Executing a change, authoring runbooks or inventing generic rollback instructions.

### EKR-029: Abstain when scoped evidence is unrelated

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-007, EKR-022
- Problem: The historical Apex report accepted a portal authentication suggestion for a payments question. Valid scope and valid citation IDs alone cannot establish relevance.
- Primary targets: `app/agents/grade_evidence.py`, `app/agents/synthesis.py`, `app/agents/verify.py`, new `tests/test_incident_abstention.py`.
- Plan:
  1. Replay the historical negative response against the current q7 expectation. Capture the runtime baseline before deciding whether production changes are necessary.
  2. Test empty, unrelated, weak, partial and relevant evidence. Use existing bounded grading and verification. Keep the final evidence requirement even when optional grading is off.
  3. Preserve supported partial facts and identify missing checks. Return the existing insufficient-evidence response with no citations when no relevant evidence exists.
- Acceptance criteria:
  - [ ] AC1: q7 returns explicit abstention, no payment details, no portal remedy and zero citations. An unrelated high-scoring hit cannot override it.
  - [ ] AC2: q5 and q6 still return their own scoped, cited fixes. Incomplete verification data does not erase a supported prior incident.
  - [ ] AC3: Grader failure cannot authorize unsupported claims or broaden scope. The graph respects its retry limit. Stream completion and saved answers agree.
  - [ ] AC4: The historical wrong answer fails the current evaluator. The runtime tests fail if the relevance check is removed. If existing behavior satisfies all criteria, ship regression coverage and proof only.
- Required verification:

```bash
pytest -q tests/test_incident_abstention.py
pytest -q tests/test_enterprise_msp_scenario.py tests/test_verify.py
pytest -q tests/test_synthesis_grounding.py tests/test_api_chat.py
```

- Proof: Save q5, q6 and q7 results with grading on and off, citation counts, retry counts and the rejected historical response.
- Docs: `docs/RAG_TUNING.md`, `docs/eval/ENTERPRISE_MSP_DEMO.md`.
- Out of scope: Global refusal thresholds tuned to one fixture, cross-workspace fallback or additional agent loops.

### EKR-030: Turn reviewed resolutions into regression cases

- Priority: `P2`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-022, EKR-023, EKR-027
- Problem: A fixed demo suite cannot capture newly observed recurrence patterns or failed mitigations.
- Primary targets: New `app/eval/resolution_cases.py`, `tests/test_resolution_cases.py`, existing `app/eval/incident_recall.py`.
- Plan:
  1. Convert explicitly supplied, sanitized synthetic approval fixtures into candidate cases. Use only symptoms known at the incident start as query text.
  2. Keep answers, outcomes and evidence labels separate from searchable input. Record case version, source resolution version and review decision.
  3. Require a distinct reviewer to approve a case for the scored set. Reject duplicates, stale labels and train/test overlap within one incident family.
- Acceptance criteria:
  - [ ] AC1: Repeated conversion yields stable case IDs. No fix, future outcome or hidden source ID leaks into the question. Unapproved or mixed-scope inputs fail closed.
  - [ ] AC2: Candidates cannot affect the scored baseline until independent review. A reviewer can reject incorrect labels and record why.
  - [ ] AC3: A superseding version triggers review without silently replacing historical expectations. Cases from one recurrence chain stay in one evaluation split.
  - [ ] AC4: At least one reviewed positive and one no-match case run through EKR-022. A deliberately mislabeled result fails. No live database access or external model call occurs.
- Required verification:

```bash
pytest -q tests/test_resolution_cases.py
pytest -q tests/test_incident_recall_eval.py tests/test_incident_memory_roundtrip.py
```

- Proof: Attach a synthetic input, candidate, separate review decision, scored case and rejection trace. Show stable IDs on replay.
- Docs: `docs/eval/ENTERPRISE_MSP_DEMO.md`.
- Out of scope: Exporting real customer records, production scheduling, training or automatic label promotion.

### EKR-031: Compare retrieval settings on the same cases

- Priority: `P2`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-022, EKR-025
- Problem: Base settings and named profiles differ. Comparing whole profiles cannot establish which option improved long-term recall.
- Primary targets: New `scripts/compare_incident_retrieval.py`, `tests/test_incident_retrieval_comparison.py`; `app/rag/profile.py`, `app/ingestion/contextual.py`, `app/agents/retrieval.py` as measurement boundaries.
- Plan:
  1. Freeze corpus, cases, clock, model, top five cutoff and query order. Record effective settings after profile overrides. Use disposable indexes with production ingestion and ranking paths.
  2. Compare dense retrieval with hybrid search, reranking, contextual prefixes and recency individually against the same baseline. Reindex when indexed inputs change. Record an actual execution signal for each variant.
  3. Report per-case ranks, recall, irrelevant matches, scope violations, latency and indexing time. Split identification queries from symptom-only queries. Repeat timed runs and record sample counts.
- Acceptance criteria:
  - [ ] AC1: Every comparison uses identical scope and case IDs. An unavailable model, a missing sparse index or a silent fallback marks the comparison incomplete and returns nonzero.
  - [ ] AC2: Include the 12-month case and recent distractor. Report regressions per case, even if the mean improves. No unauthorized result is acceptable.
  - [ ] AC3: Recommend a follow-up only for a measured gain with no loss on protected cases, no increase in misleading matches and no scope violations. Document latency tradeoffs. No winner is a valid outcome.
  - [ ] AC4: The runner leaves application defaults, production collections and the saved Apex baseline unchanged. Unit tests reject mismatched corpora and fabricated variant labels.
- Required verification:

```bash
pytest -q tests/test_incident_retrieval_comparison.py tests/test_rag_profile.py
pytest -q tests/test_hybrid_search.py tests/test_contextual_upsert.py tests/test_ranking_controls.py
python scripts/compare_incident_retrieval.py --out "$PROOF_DIR/comparison.json"
```

- Proof: Attach the configuration diff, corpus digest, actual variant execution markers, per-case results, sample counts and recommendation. Label this as retrieval evidence only.
- Docs: `docs/RAG_TUNING.md`.
- Out of scope: Changing production flags, provider selection or introducing a new embedding service.

### EKR-032: Verify the incident recall release candidate

- Priority: `P1`
- Status: `todo`
- Claim: unclaimed
- Dependencies: EKR-001, EKR-003, EKR-004, EKR-021, EKR-023, EKR-028, EKR-029
- Problem: An old aggregate score cannot prove that the current build recalls an approved fix, explains recurrence and refuses an unrelated question.
- Primary targets: New `scripts/check_incident_recall_report.py`, `tests/test_incident_recall_report.py`; `scripts/e2e_enterprise_msp.py`, `tests/test_apex_local_llm.py`, `docs/eval/ENTERPRISE_MSP_DEMO.md`.
- Plan:
  1. Write a report checker against the current manifest and query definitions. Capture fixture digests, revision plus working-tree fingerprint, effective model and settings, actual modes and run times. Reject stale or incomplete artifacts.
  2. Run the complete Apex flow on isolated infrastructure with the declared modes. Independently run the approved-memory round trip. Markdown tickets alone do not prove that flow.
  3. Review the full synthetic answers and supporting passages for q2, q3, q7 and q8. Save sanitized full answers in the run folder if the runner stores only previews. Keep failed runs and distinguish ingestion, retrieval, synthesis and verification failures.
- Acceptance criteria:
  - [ ] AC1: Reject missing, duplicate, skipped, wrong-mode and failed cases, missing ingest results, incorrect scope and stale fixture digests. Recompute results from case details. The historical seven-case report cannot pass.
  - [ ] AC2: Every manifest item completes. Every current query runs in its declared mode and passes, including q7 with zero citations and q8 with both earlier incidents, the missed canary and the approved order. No cross-scope evidence appears.
  - [ ] AC3: A fresh validator checks each material claim in q2, q3 and q8 against the cited passages, including restore, prerequisites and verification thresholds. An unsupported action blocks sign-off even if the automated score passes.
  - [ ] AC4: The approval-to-new-session test and the full backend suite pass. Record suite skips separately. No required scenario, assertion or integration check may skip. Any unmet criterion blocks release evidence.
- Required verification:

```bash
pytest -q tests/test_incident_recall_report.py tests/test_enterprise_msp_scenario.py
pytest -q tests/test_incident_memory_roundtrip.py tests/test_incident_abstention.py
python scripts/e2e_enterprise_msp.py --base-url http://127.0.0.1:8100 \
  --out "$PROOF_DIR/apex.json"
python scripts/check_incident_recall_report.py --report "$PROOF_DIR/apex.json"
pytest -q
```

- Proof: Attach the checked report, rejected historical report diagnostic, per-claim review, approval trace, suite summary and independent rerun. Use a new output path for each attempt. Do not use `--fast` or a preview as release evidence.
- Docs: Link the dated sanitized result and unresolved failures from `docs/eval/ENTERPRISE_MSP_DEMO.md`. Preserve the August report as historical evidence.
- Out of scope: Deployment, promotion, writing to the daily instance or weakening a failing test. Open a focused follow-up for each product defect.

### EKR-033: Task-scoped automatic conversation memory

- Priority: `P2`
- Status: `in_progress`
- Claim: unclaimed
- Dependencies: EKR-002, EKR-006
- Decision record: [ADR-0007](architecture/ADR-0007-task-scoped-conversation-memory.md).
- Problem: Within a session the model sees only the last few turns, and across sessions nothing carries forward unless a human approves a resolution. A user continuing the same piece of work in a new session loses yesterday's reasoning.
- Primary targets: `app/models/db.py` (`Task`, `ChatSession.task_id`), `alembic/versions/0010_tasks.py`, `app/api/tasks.py`, `app/api/sessions.py`, `app/ingestion/chat_ingest.py`, `app/api/chat_persistence.py`, `app/vectordb/search.py`, `app/agents/retrieval.py`, `app/models/schemas.py`, `frontend/src/types/index.ts`.
- Plan:
  1. Add a `Task` scope under project and a nullable `ChatSession.task_id`. Untasked sessions keep current behavior.
  2. On a `completed` turn in a task-scoped session, summarize the session and write one `conversation_memory` chunk keyed by `task_id`. Rewrite per session, not per message.
  3. Recall it only through a dedicated `task_id`-filtered query, and exclude `conversation_memory` from the project-wide query so it cannot leak across tasks. Share within tenant and project, not per user.
  4. Clamp its rank below `resolved_incident`. Keep citation `source_type` parity across backend, synthesis, and frontend.
- Acceptance criteria:
  - [ ] AC1: A `completed` turn in a task-scoped session writes exactly one `conversation_memory` chunk, idempotent per session. Streaming, interrupted, failed, untasked, and generic turns write nothing.
  - [ ] AC2: A new session on the same task recalls that chunk through `retrieve`. A session on a different task in the same project does not.
  - [ ] AC3: Cross-tenant and cross-project isolation holds. Negative tests for both.
  - [ ] AC4: Given equal similarity, a `resolved_incident` chunk ranks above a `conversation_memory` chunk.
  - [ ] AC5: `test_source_type_contract.py` passes with `conversation_memory` present in backend literal, synthesis labels, and frontend union.
- Required verification:

```bash
cd backend && pytest -q tests/test_task_conversation_memory.py tests/test_source_type_contract.py
cd backend && pytest -q && ruff check app tests && lint-imports
cd frontend && npm run test
```

- Out of scope: Retention and expiry of `conversation_memory` (EKR-017), a memory-library view for it, cross-project or per-user recall.

## Existing backlog items that remain authoritative

Do not create duplicate tasks for these items:

- `STAB-011`: Chat streaming and session failure visibility
- `STAB-013`: CI expansion, Python runtime alignment, migration smoke, Qdrant-sensitive coverage, and frontend production gates
- `STAB-014`: Redis-backed multi-worker rate limiting

Track their status in [`STABILITY_HARDENING_BACKLOG.md`](./STABILITY_HARDENING_BACKLOG.md). When an EKR task depends on one of them, add the STAB ID to the EKR dependency field before claiming it.

## Independent validation record

Append this block to the progress log when an item reaches a terminal state:

```text
### YYYY-MM-DD: EKR-NNN

- Status: done | blocked | deferred
- Factory run: YYYYMMDD-slug
- Implementer:
- Reviewer:
- Validator:
- Changed files:
- Red evidence:
- Revision, working-tree fingerprint and environment:
- Acceptance evidence per ID: test or inspection, expected, observed, proof link
- Independent rerun: validator, report link, handoff gate exit
- Skipped or blocked checks and reason:
- Required commands:
  - command -> exit code and result
- Additional commands:
- Docs updated:
- Follow-up risks:
```

## Progress log

### 2026-12-19: EKR-004

- Status: done
- Factory run: `20261219-ekr-004` (validation of the 2026-11-16 implementation, run `20261116-ekr-004`, plus review fixes)
- Implementer: factory coder (2026-11-16); review fixes by the supervisor session (2026-12-19)
- Reviewer: fresh reviewer Task. Must-fix: Azure DevOps advanced its single cursor after a failed project; a failed wiki page-tree fetch still let a cursor-less run delete that wiki's pages. Both resolved.
- Validator: three fresh validator Tasks. The first passed and flagged `404` as an unproven empty wiki. The second passed the contract but proved with a probe that a cursor-less run deleted evidence of a disabled source type. The third passed 7 of 7 rows on the final code with no defects.
- Changed files: `backend/app/connectors/syncers/azure_devops.py`, `backend/tests/test_connector_delta_reconciliation.py`, `docs/CONNECTOR_EXTENSION.md`, `docs/engineering/issues.md`
- Red evidence: `proof/red/pytest-red.txt` (3 failed: cursor advanced twice, wiki failure swallowed), `pytest-red-404.txt` (1 failed), `pytest-red-source-types.txt` (3 failed)
- Revision, working-tree fingerprint and environment: uncommitted on top of `7120e4b`; dirty tree with unrelated chat-runs work from another session; no live stack.
- Acceptance evidence per ID: AC1 3/3, AC2 5/5, AC3 11/11, AC4 25 plus the Jira comment-failure test, ADO 9/9, REGRESSION 131 passed, DOCS exit 0. Proof in `.cursor/factory-runs/20261219-ekr-004/proof/validator-final/`.
- Independent rerun: `validation-report.md` `Verdict: PASS`; validate and handoff gates exit 0.
- Skipped or blocked checks and reason: no live Azure DevOps or Jira; provider APIs are mocked per the connector workflow.
- Required commands:
  - connector regression set (10 files) -> exit 0, 131 passed
  - `uvx ruff check --ignore BLE001` on the two touched files -> clean
- Docs updated: `docs/CONNECTOR_EXTENSION.md` Decision 3a rewritten for the framework prune path; `docs/engineering/issues.md` EKR-004 update.
- Follow-up risks:
  - Azure DevOps reconciles only on its first, cursor-less run, so later upstream deletions stay indexed. It also shares one cursor across projects, so one failing project makes every run re-list all projects.
  - A transient `404` page tree advances the cursor, so older pages of that wiki may stay unindexed until a cursor reset (speculative; the pages API often omits `lastModified`).
  - Azure DevOps and GitHub call `delete_chunks_by_repo` before cloning. A failed clone leaves the repo with no code evidence. Candidate backlog item.
  - `backend/app/config.py` still documents the unused per-instance `full_reconcile_interval_hours` key.

### 2026-12-19: EKR-001

- Status: done
- Factory run: `20261109-ekr-001`
- Implementer: factory coder (2026-11-16)
- Reviewer: fresh reviewer Task, 2026-12-19. Must-fix: none.
- Validator: fresh validator Task, 2026-12-19. The first run returned FAIL on the DOCS row only: the contract greps `docs/engineering/issues.md` for "self-enrollment" and the entry never used it. After a one-sentence docs fix, a second fresh validator returned PASS.
- Changed files: `backend/app/api/auth.py`, `backend/app/security/membership.py`, `backend/tests/test_api_auth.py`, `docs/OIDC_SSO.md`, `AGENTS.md`, `docs/engineering/issues.md` (code in `9d2c012`; the 2026-12-19 docs edit is uncommitted)
- Revision, working-tree fingerprint and environment: `9d2c012` code; dirty tree with unrelated chat-runs work from another session; no live stack.
- Acceptance evidence per ID: AC-1 to AC-5, TENANT, DOCS, LINT, REGRESSION-AUTH, REGRESSION-REGISTER all exit 0. Proof in `.cursor/factory-runs/20261109-ekr-001/proof/validator-rerun/`.
- Independent rerun: `validation-report.md` `Verdict: PASS`; validate gate exit 0; handoff gate exit 0.
- Skipped or blocked checks and reason: SSE row is Required=no (not applicable).
- Required commands:
  - `pytest tests/test_api_auth.py -q` -> exit 0, 14 passed
- Docs updated: `docs/engineering/issues.md` EKR-001 entry states the self-enrollment boundary in Symptoms and Prevention.
- Follow-up risks: two concurrent registrations with the same new tenant name can hit the unique constraint and return `500` instead of `409`. E2E scripts that fall back to login on `409` fail when the tenant exists but the script user does not.

### 2026-12-14: EKR-006

- Status: `done`
- Factory run: `20261214-ekr-006`
- Implementer: parent agent. Reviewer: fresh Task. Validator: fresh Task.
- Changed files: `backend/app/agents/synthesis.py`, `backend/app/api/chat.py`, `backend/app/api/incident_memory.py`, `backend/app/api/sessions.py`, `backend/tests/test_citation_identity.py` (new, 18 tests), `frontend/src/lib/session-scope.ts` (new), `frontend/src/lib/project-selection.ts` (new), `frontend/src/components/chat/chat-interface.tsx`, `frontend/src/components/layout/context-selector.tsx`, three frontend test files
- Red evidence: `proof/red/pytest-red.txt` (11 failed: no citation `id`, empty draft evidence, forged evidence approved). Review fix: `proof/red/pytest-red-review-fix.txt`. Frontend: `proof/red/session-scope-red.txt`, `proof/red/project-selection-red.txt`.
- Acceptance evidence per ID:
  - AC1: SSE and persisted citations carry `id`; trace stores `cited_chunk_ids` and `retrieved_chunk_ids`; session history exposes `id`. 2 passed.
  - AC2: draft from a real synthesis run lists the cited IDs only; approval stores them; legacy messages without IDs still approve. 3 passed.
  - AC3: forged model IDs never persist; approval returns 422 for unknown evidence IDs and unpersisted citations, replaces edited citations with the persisted copy, deduplicates. 7 passed.
  - AC4: scoped and generic citations keep tenant metadata and `id`; chat and session creation reject a tenant or project that does not match; approval ignores persisted citations stamped with another tenant. 6 passed.
- Independent rerun: `validation-report.md` `Verdict: PASS`, 8 rows exit 0, handoff gate exit 0. Rows re-run after the browser fixes: AC 18 passed, regression 88 passed, frontend 18 passed plus `tsc`, full backend 1028 passed / 12 skipped, full frontend 94 passed.
- Browser E2E on the isolated stack (`:3100` / `:8100`, synthetic data, local Ollama `qwen3.5`): `proof/e2e/`. A real chat cited point `8357b56b-…` (tenant 1, project 4); the draft modal showed 1 evidence chunk; approval stored the ID in `incident_resolutions.summary_json`, the `resolved_incident` Qdrant payload, and Neo4j `SUPPORTED_BY` edges from `Incident` and `IncidentResolution`. Switching workspace cleared the open session, and the Globex answer landed in its own session with tenant 4 citations only.
- Problems found and fixed:
  - Review must-fix: `/api/chat` did not compare the request tenant with the session tenant, so another tenant's evidence could enter a session and pass approval. Chat now returns 422; approval drops citations stamped with another tenant.
  - Browser E2E: the chat UI kept the open session after a workspace switch (would now 422). `sessionMatchesScope` clears it.
  - Browser E2E (pre-existing): the context selector auto-picked the previous tenant's first project after a switch because the bootstrap project list was stale, so every post-switch send failed with `project_id does not belong to tenant_id`. `projectToSelect` filters by `tenant_id` and corrects a stale selection.
  - Browser E2E (pre-existing): `POST /api/sessions` accepted a project from another tenant. It now returns 422.
- Docs updated: `docs/INCIDENT_CONTEXT_GRAPH_SPEC.md`, `AGENTS.md` incident-memory section, `docs/engineering/issues.md`.
- Follow-up risks:
  - Retrieved-but-uncited IDs are approvable evidence; the graph does not distinguish cited from retrieved-only.
  - Legacy citations without `id` match only on exact equality; clients that drop null fields get 422 on old sessions.
  - Automation-run evidence still stores retrieved IDs as `evidence_chunk_ids` without validation.
  - The isolated dev stack runs `AUTH_DISABLED=true`, so the browser run exercised a single dev user; per-user authorization was covered by tests only.

### 2026-12-14: EKR-005

- Status: `done`
- Factory run: `20261214-ekr-005`
- Implementer: parent agent. Reviewer: fresh Task. Validator: fresh Task.
- Changed files: `backend/app/indexing/source_identity.py` (new), `backend/app/indexing/fingerprint.py`, `backend/app/indexing/versioned_upsert.py`, `backend/app/ingestion/common.py`, `backend/app/ingestion/source_code.py`, `backend/app/vectordb/delete.py`, `backend/app/vectordb/collections.py`, `backend/app/api/ingest.py`, `backend/app/agents/synthesis.py`, GitHub and Azure DevOps syncers, `backend/scripts/cleanup_legacy_source_code_points.py` (new), `backend/tests/test_source_identity.py` (new, 36 tests), `backend/tests/test_source_code_git_ingest.py`
- Red evidence: `proof/red/collision-demo-head.txt` (HEAD `87cae85`: two repos with `src/retry.py`, one point stored, `acme/payments` left with 0 points). `proof/red/pytest-red.txt` (collection error), `proof/red/git-ingest-red.txt` (5 failed), fix loop 1 `proof/red/fix-loop-1-red.txt` (4 failed).
- Revision and environment: validated on HEAD `87cae85` plus the uncommitted slice. In-memory Qdrant for tests; live row on the contexto-dev Qdrant server `:6334` in a throwaway collection. Hashes in `proof/validator/environment.txt`.
- Acceptance evidence per ID:
  - AC1: same path in two repos, and the same repo name on two providers, store disjoint point sets. `TestNoCollision`, 4 passed.
  - AC2: re-ingesting one repo leaves the other byte-identical; re-ingest (versioned and delete-before paths) and `delete_chunks_by_repo` never cross tenant, project or provider. 7 passed.
  - AC3: identical re-ingest keeps point IDs and one revision; non-code IDs equal the pre-change formula. 4 passed.
  - AC4: payload keeps `source_name`/`file_path` as the relative path plus `repo`, `repo_provider`, `source_key`; evidence and citations return `repo`; owner-qualified git-URL names; syncers pass `github.com` / `dev.azure.com`. 16 passed.
  - AC5: re-ingest removes only the same repo's legacy points; cleanup honours scope and dry-run, second run 0, CLI refuses an unscoped delete without `--all-tenants`. 5 passed.
- Independent rerun: `validation-report.md` `Verdict: PASS`, 10 rows exit 0, 8 validator mutations caught, handoff gate exit 0.
- Required commands:
  - `pytest tests/test_source_identity.py -q` -> exit 0, 36 passed
  - `pytest tests/test_source_code_ingestion.py tests/test_indexing_versioned.py -q` -> exit 0 (inside the 98-test regression row)
- Additional commands:
  - Wider regression (graph/KG enqueue, contextual upsert, index metadata, connector syncers, delta reconciliation) -> 45 passed
  - `uvx ruff check` new files strict, touched indexing files with pre-existing `BLE001` ignored -> clean
  - Mutation checks: `proof/green/mutations.txt`, 31 of 31 caught
  - Live: `proof/green/live_identity.py` on contexto-dev Qdrant -> every check PASS, collection dropped. Cleanup CLI dry-run on contexto-dev `knowledge_chunks`: 1 legacy point matched, none deleted.
- Problems found and fixed:
  - Review must-fix: no test pinned tenant/project in the identity delete filter (a mutation stripping both survived). Added `TestScopeIsolation`.
  - Owner-qualified names made `delete_chunks_by_repo` able to delete a same-named repo from another provider. It now takes `repo_provider` and the syncers pass it.
  - One mutation in the first harness run did not disable the code it targeted; rewritten.
- Docs updated: `docs/CONNECTOR_EXTENSION.md` Decision 7, `docs/EMBEDDING_OPS.md` "Source-code identity reindex", `docs/engineering/issues.md`.
- Follow-up risks:
  - KG extraction, `search_chunks_by_source` (MCP `get_document_content`, knowledge tools) and synthesis relevant-file dedup still key on path, so two repos sharing a path merge on those read paths within one project.
  - Case differences and `*.visualstudio.com` URLs give one repository two identities (duplicates, no data loss). Zip uploads without `repo_name` share `uploaded-repo`.
  - Existing source-code points stay legacy until each repo is resynced or the cleanup runs.

### 2026-12-14: EKR-021

- Status: `done`
- Factory run: `20261214-ekr-021`
- Implementer: parent agent. Reviewer: fresh Task. Validator: fresh Task.
- Changed files: `backend/scripts/e2e_enterprise_msp.py`, `backend/tests/test_apex_ingest_completion.py` (new, 27 tests), `docs/eval/ENTERPRISE_MSP_DEMO.md`
- Red evidence: `proof/red/pytest-red.txt` (20 failed). `proof/red/baseline-current-main.txt`: the previous runner sent 8 chat requests after a failed job, a pending upload without `job_id` and a stalled job. Fix loop 1: `proof/red/fix-loop-1-red.txt` (5 failed).
- Revision, working-tree fingerprint and environment: validated on HEAD `196ddb5` plus the uncommitted slice, committed afterwards. Isolated `:8100` backend with a Celery worker, `ASYNC_INGEST_ENABLED=true`, Ollama `nomic-embed-text`. Hashes in `proof/validator/environment.txt`.
- Acceptance evidence per ID:
  - AC1: immediate completion and `queued -> running -> completed` count once per entry; first chat request follows the last status read. `TestCompletion`, 3 passed.
  - AC2: failed job, missing or invalid `job_id`, upload HTTP error or transport error, denied status read, unreadable status body, unknown state and timeout each exit 1 with a reason and 0 chat requests. `TestFailures`, 14 passed.
  - AC3: `--skip-ingest` sends no ingest requests, `--skip-queries` waits and fails on a failed job, both flags exit 1. `TestModes`, 4 passed.
  - AC4: coverage flags missing, duplicate, wrong-scope and incomplete entries (`TestCoverage`, 6 passed). Live `:8100` ingest-only run: 18 of 18 completed, coverage ok, 16 entries observed `queued` before `completed`, report order and keys match the manifest (`proof/validator/ingest.json`, `spot-checks.txt`).
- Independent rerun: `validation-report.md` `Verdict: PASS`. Handoff gate exit 0. Live negative `--job-timeout 0`: exit 1, 16 timeouts with reasons, 0 `/api/chat` requests in the `:8100` log.
- Skipped or blocked checks and reason: a full live query run. Query grading is out of scope and unchanged.
- Required commands:
  - `pytest -q tests/test_apex_ingest_completion.py` (four `-k` selections) -> exit 0, 27 passed in total
  - `pytest -q tests/test_enterprise_msp_scenario.py tests/test_api_ingest_status_auth.py tests/test_apex_ingest_completion.py` -> exit 0, 56 passed
  - `python scripts/e2e_enterprise_msp.py --base-url http://127.0.0.1:8100 --skip-queries --out "$PROOF_DIR/ingest.json"` -> exit 0, `18 18 True queued_then_completed 16`
- Additional commands:
  - `uvx ruff check` on the runner and the new tests -> clean
  - Mutation checks: `proof/green/mutations.txt`, 16 of 16 caught (`mutate.py`, 60-second limit per mutation)
- Problems found and fixed:
  - Mutation "deadline ignored" hung the suite. The fake clock now fails after 3600 fake seconds.
  - One mutation anchor matched the identical status check in `auth()`. The harness now requires unique anchors.
  - Review found that `wait_job` crashed on a status read transport error or a non-object body, writing no report and leaving the previous one on disk. Those outcomes now record reasons.
  - The default dev config ingests documents synchronously, so the first live run never polled. The live row now requires `ASYNC_INGEST_ENABLED=true` and at least one `queued` entry.
  - Ruff on the touched runner flagged older code (`except Exception`, `timezone.utc`, `re.I`, a shebang on a non-executable file). Fixed in the same change.
- Docs updated: `docs/eval/ENTERPRISE_MSP_DEMO.md` section "Ingest completion gate (EKR-021, 2026-12-14)".
- Follow-up risks:
  - Email and source-code uploads still run synchronously, so live polling covers documents only.
  - Coverage compares runner results to the manifest. It does not read back server-side scope; EKR-002 and EKR-014 own that.

### 2026-12-14: EKR-022

- Status: `done`
- Factory run: `20261214-ekr-022`
- Implementer: parent agent. Reviewer: fresh Task. Validator: fresh Task.
- Changed files: `data/apex-msp-scenario/recall_cases.json` (new), `backend/app/eval/incident_recall.py` (new), `backend/tests/test_incident_recall_eval.py` (new, 33 tests), `docs/eval/ENTERPRISE_MSP_DEMO.md`
- Red evidence: `proof/red/pytest-red.txt` (import error, exit 2). Fix loop 1: `proof/red/fix-loop-1-red.txt` (4 failed).
- Revision, working-tree fingerprint and environment: validated on HEAD `1f6a2047` plus the uncommitted slice, committed afterwards. File hashes in `proof/validator/environment.txt`. Python 3.14.3.
- Acceptance evidence per ID:
  - AC1: 8 cases, one per required kind, with symptom-only questions. `proof/validator/EKR-022-AC1.txt`, 4 passed.
  - AC2: distinct top-5 recall, hand-calculated 0.5 with HB-9104 repeated and HB-4412 at rank 6. No-match excluded. `EKR-022-AC2.txt`, 4 passed.
  - AC3: unrelated citation, wrong answer with the correct source, two reversed-order phrasings, denied restore and false success each fail. `EKR-022-AC3.txt`, 10 passed.
  - AC4: out-of-scope retrieved chunk, missing scope, duplicate IDs, empty suite and an uncited in-scope suggestion are rejected. `EKR-022-AC4.txt`, 13 passed.
  - Controls: `proof/validator/controls.json`, `ok: true`, 8/8 correct controls, 13 incorrect controls fail exactly their declared checks.
- Independent rerun: `validation-report.md` `Verdict: PASS`. Handoff gate exit 0.
- Skipped or blocked checks and reason: none. Offline only, so no live model or :8100 run applies.
- Required commands:
  - `pytest -q tests/test_incident_recall_eval.py` -> exit 0, 33 passed
  - `pytest -q tests/test_rag_eval_metrics.py tests/test_eval_rag.py tests/test_incident_recall_eval.py` -> exit 0, 53 passed
  - `python -m app.eval.incident_recall --out "$PROOF_DIR/controls.json"` -> exit 0
- Additional commands:
  - `uvx ruff check` on the module and tests -> clean. `ruff` is not installed in `backend/.venv`.
  - Mutation checks: `proof/green/mutations.txt`. The tests caught all 7 evaluator mutations.
- Problems found and fixed:
  - The first mutation pass let an uncited in-scope suggestion count as abstention. Added a test.
  - Review found two wrong answers that passed every check: "deploy 7.2.4 only after raising MAX_CHANNELS to 80" (rc-01), and a denied DR restore (rc-04). Added `cap-before-patch` and `restore-denied` forbidden claims and tightened `restore-reverted`.
  - `-k "recall"` matched the module name and selected every test. The contract now uses `TestRecall`.
- Docs updated: `docs/eval/ENTERPRISE_MSP_DEMO.md` section "Score incident recall offline (EKR-022)".
- Follow-up risks:
  - Fact and forbidden checks are regex proxies, so a reworded wrong claim can pass. The rc-01 `patch-before-cap` fact still matches a reversed order. Only the forbidden claim catches it.
  - Citations are not cross-checked against `retrieved`. Recall trusts each item's `incident_id`. Suite validation can raise `KeyError` or `re.PatternError` instead of `ValueError`. These are listed under Optional in `review-report.md`.

### 2026-12-14: Incident recall issue planning

- Added EKR-021 through EKR-032 to this backlog. No implementation or validation claims.
- The August report used seven queries. The current Apex working tree adds stricter grading and HB-9312. Require fresh evidence and a separate approval round trip because the Apex ticket fixtures describe memory without creating it.
- Keep retrieval experiments separate from release verification. Do not change defaults based on vendor benchmarks.
- Corrected the EKR-006 regression command to use the existing synthesis streaming test module.

### 2026-11-09: Backlog created

- Status: `done`
- Summary:
  - Converted the enterprise knowledge review into 20 dependency-ordered implementation slices.
  - Kept authored content and external workflow in systems of record.
  - Kept the graph incident-scoped and Qdrant-backed.
  - Referenced STAB-011, STAB-013, and STAB-014 instead of duplicating them.
- Verification:
  - Reviewed task targets against the current backend, frontend, graph, connector, factory, and operations structure.
  - No production code or runtime behavior changed.

### 2026-11-16: P0 planning

- Status: `done`
- Summary:
  - Explored EKR-002 through EKR-005 against current code. Added the extra scope found to each item.
  - Recorded decisions: per-scope cursors and periodic snapshots (EKR-004), `404` for foreign projects (EKR-002), history-only legacy attachment URLs (EKR-003).
  - Order: finish EKR-001, then EKR-004 and EKR-005, then EKR-002, then EKR-003.

### 2026-11-16: EKR-001

- Status: `in_progress` (implementation complete and committed; independent validation pending)
- Factory run: `20261109-ekr-001`
- Changed files: `backend/app/api/auth.py`, `backend/app/security/membership.py`, `backend/tests/test_api_auth.py`, `docs/OIDC_SSO.md`, `AGENTS.md`, `docs/engineering/issues.md`
- Required commands:
  - `pytest tests/test_api_auth.py -q` -> exit 0, 14 passed
- Docs updated: `docs/OIDC_SSO.md`, `AGENTS.md`, `docs/engineering/issues.md`
- Follow-up risks: E2E scripts that fall back to login on `409` fail when the tenant exists but the script user does not.

### 2026-11-16: EKR-004

- Status: `in_progress` (implementation complete and committed; independent validation pending)
- Factory run: `20261116-ekr-004`
- Changed files: `backend/app/connectors/delta.py`, `backend/app/connectors/syncers/base.py`, `jira.py`, `confluence.py`, `azure_devops.py`, `onenote.py`, `backend/app/config.py`, `backend/tests/test_connector_delta_reconciliation.py`, `backend/tests/test_connector_delta.py`, `.env.example`, `AGENTS.md`, `docs/CONNECTOR_EXTENSION.md`, `docs/engineering/issues.md`
- Red evidence: 19 of 19 reconciliation tests failed before the change. A second Jira delta run deleted `{'ALPHA/1', 'ALPHA/3'}`.
- Required commands:
  - `pytest tests/test_connector_delta_reconciliation.py tests/test_connector_delta.py -q` -> exit 0, 24 passed
  - `pytest tests/test_connectors_syncers.py tests/test_m365_syncers.py tests/test_sharepoint_syncer.py tests/test_connector_activity_metadata.py -q` (with the two above) -> exit 0, 53 passed
- Additional commands:
  - `pytest -q` -> exit 0, 880 passed, 4 skipped
  - `uvx ruff check --select F,E9` on touched files -> clean
- Follow-up risks: a persistent Jira comment `403` blocks that project's cursor. The first run after deploy is a complete snapshot and re-ingests items the bug deleted, so it runs longer than usual.
