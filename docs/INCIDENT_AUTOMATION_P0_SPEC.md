# Incident Automation P0 Spec (Jira First)

## Problem

Support and engineering teams switch across multiple customers and projects. Repeated production incidents appear months later, but prior resolution context is hard to recover quickly from Jira tickets, docs, code, and chats.

P0 goal: make Jira issue events trigger tenant-safe incident reasoning, then allow human-approved write-back and canonical incident memory persistence for future retrieval.

## User Story

As an on-call engineer for a tenant/project, when a Jira issue is created or updated, I want Contexto to generate grounded triage/root-cause/fix-plan guidance with citations so I can respond faster and avoid re-solving known incidents.

## Scope (P0)

- Jira event-triggered automations.
- Jira-shaped automation prompt generation.
- Human-approved automation run finalization.
- Optional Jira comment write-back after approval.
- Canonical incident memory persistence (`resolved_incident`) and retrieval boost.

## Out Of Scope (P0)

- Automatic posting without approval.
- Replacing Jira workflows, statuses, or assignment logic.
- Azure DevOps write-back (phase 2).
- New ticket lifecycle UI beyond approval/write-back controls.

## Contracts

### Automation Event Catalog

`GET /api/automations/event-catalog` includes Jira connector events:

- `jira:issue_created`
- `jira:issue_updated`
- `jira:comment_created`

### Jira Webhook

`POST /api/webhooks/jira`

- Verifies webhook signature using shared secret (`JIRA_WEBHOOK_SECRET`).
- Matches `ConnectorInstance` by connector + tenant + project-configured Jira project.
- Filters and dispatches matching enabled automations.
- Enqueues `run_automation` (Celery) or background fallback.

### Automation Prompt Builder

`build_automation_query(...)` produces Jira-specific prompt fields:

- issue key, summary, description, status, priority
- project key
- reporter/assignee when available
- event type and action

### Approval + Write-Back

New API route set under `backend/app/api/incident_memory.py`:

- Approve an automation run.
- Optional Jira comment publish (opt-in on request).
- Persist canonical incident memory record linked to `automation_run_id`.

### Incident Memory Model

`IncidentResolution` fields:

- `tenant_id`, `project_id`
- `automation_run_id`, `connector_instance_id`
- `external_issue_key`
- `summary_json`
- `approved_by_user_id`
- timestamps

Vector memory is persisted as `source_type="resolved_incident"` for retrieval.

## Security And Tenancy Constraints

- Enforce tenant access for webhook dispatch, approval, and write-back.
- Fail closed on invalid/missing Jira signature.
- Never log or persist plaintext OAuth tokens.
- Return explicit reconnect/permission errors when Jira write scope is missing.
- Keep write-back opt-in; no automatic outbound mutation.

## Acceptance Criteria -> Test Mapping

1. **Jira event catalog support**
   - `backend/tests/test_api_automations.py` validates catalog includes Jira events and create/update validation honors connector-specific events.

2. **Jira webhook dispatch**
   - `backend/tests/test_automation_dispatch.py` validates Jira webhook matches automations and enqueues runs.

3. **Jira prompt shaping**
   - `backend/tests/test_automation_runner.py` validates Jira trigger summary and prompt fields.

4. **Approval + optional write-back**
   - New tests validate approving a run can optionally publish Jira comment and records success/failure cleanly.

5. **Canonical memory persistence**
   - New tests validate `IncidentResolution` row creation and vector ingest as `resolved_incident`.

6. **Similar-incident retrieval boost**
   - Retrieval tests validate relevant `resolved_incident` evidence is surfaced/ranked for matching issue symptoms.

7. **No regression for GitHub automation path**
   - Existing automation dispatch/runner tests continue to pass.

## Rollout Notes

- Start with Jira-only write-back.
- Maintain GitHub automation behavior unchanged.
- Promote to Azure DevOps after Jira path is stable in tests and local verification.
