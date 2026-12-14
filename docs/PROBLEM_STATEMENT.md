# Contexto - Problem Statement

## The Core Problem

Support and engineering teams operate across multiple customers and multiple projects at the same time. The same production issue can reappear months later, but the context and past resolution are hard to recover quickly.

Knowledge is spread across tickets, docs, chats, and source code. When incidents happen, teams lose time rebuilding context instead of resolving the issue. This causes:

- **Slow incident response**: engineers spend time searching, not fixing.
- **Resolution drift**: similar issues get different fixes because prior history is not easy to find.
- **Knowledge loss over time**: hard-won production learnings are buried in old tickets or chats.
- **High context-switch cost**: moving between customers/projects repeatedly is error-prone.
- **Weak auditability**: teams cannot easily prove why a recommendation was made.

## Product goal (North Star)

> Contexto is the institutional memory layer for engineering and support teams. It remembers how problems were resolved, understands what changed, and delivers evidence-backed guidance when they happen again.

Confluence stores what people wrote. Jira records what people did. GitHub records what changed. Contexto should connect those records to explain what happened and what to do next.

Contexto must integrate with these systems of record, not replace them. Keep evidence within the authorised tenant and project scope.

### End-state outcome (do not drift)

When an incident recurs months later, an engineer should be able to identify the previous fix and judge whether it still applies. Contexto should cite what changed since the original incident, distinguish approved work from completed work and flag missing evidence before recommending action.

### Value loop

1. Ingest/sync from systems of record  
2. Remember in tenant/project-scoped indexes  
3. Retrieve similar historical evidence  
4. Synthesize cited, grounded guidance  
5. Expose via chat UI, API, CLI, and MCP (callable memory infrastructure — not UI-only)

### Product spine

Retrieval quality, ingestion/sync fidelity, tenant/project isolation, and citation-backed grounding are the product. The LLM reasons over that memory; it is not the product. “Agentic” means constrained orchestration (Gatekeeper → Retrieve → Synthesis), not free-form multi-agent autonomy.

Agent operating copy and anti-drift checks: [`AGENTS.md`](../AGENTS.md), [`.cursor/rules/project-goal-guardrails.mdc`](../.cursor/rules/project-goal-guardrails.mdc), [`docs/architecture/ADR-0001-contexto-system-boundary.md`](architecture/ADR-0001-contexto-system-boundary.md).

## Product Boundary (What Contexto Is And Is Not)

### Contexto is responsible for

- Cross-source retrieval across tenant/project-scoped knowledge.
- Long-term memory of resolved incidents and support conversations.
- Grounded recommendations with citations and confidence signals.
- Incident-focused reasoning modes (triage, root cause, fix plan, incident commander).

### Contexto is not responsible for replacing

- Jira or Azure DevOps as ticket/workflow systems.
- Confluence, SharePoint, or docs platforms as authoring systems.
- GitHub or Azure Repos as code systems.
- Slack/Teams as collaboration systems.
- Cursor as coding and implementation execution surface.

## Solution Shape

1. **Ingest and sync** knowledge from authoritative sources (documents, tickets, chats, code, connector data).
2. **Preserve tenant and project isolation** so each customer context stays secure and scoped.
3. **Store retrievable memory** in vector and metadata indexes, including resolved-issue summaries.
4. **Retrieve similar historical evidence** when a new issue or question arrives.
5. **Generate cited guidance** for triage/root-cause/fix planning without inventing unsupported claims.

## Primary User Story

When a production issue is raised for a customer/project, an engineer should be able to ask Contexto and immediately get:

- similar past incidents and what resolved them,
- relevant code/docs/ticket evidence,
- a grounded action plan with rollback and validation guidance,
- citations to the original sources.

## Sample Scenario

An issue reappears after six months in a customer project.

Instead of manually searching old tickets and docs, the team asks Contexto. Contexto returns the previous incident summary, linked evidence, and a recommended fix path based on tenant/project-scoped history.

## Success Metrics

- Reduced MTTR for repeated and known production issues.
- Higher first-response quality for context-switched engineers.
- Increased reuse of prior resolutions across time.
- Fewer unsupported answers due to citation-backed responses.
- Clear tenant-safe audit trail for every recommendation.

## Living decision (2026-08-13)

Anti-drift narrative (end-state outcome, value loop, product spine, constrained agent graph, anti-drift checks) was made explicit in this file, `AGENTS.md`, and `.cursor/rules/project-goal-guardrails.mdc` so agents and architects do not reinterpret Contexto as a chatbot/workflow suite. Boundary ADRs remain ADR-0001 / ADR-0002.

## Living decision (2026-12-14)

The [Apex evaluation](eval/ENTERPRISE_MSP_DEMO.md#local-results-2026-12-14) showed why finding a document falls short: the answer cited the restore note but missed the restore as the trigger. This goal, `AGENTS.md` and the project guardrails now define institutional memory by whether an engineer can explain a recurrence and assess the previous fix.
