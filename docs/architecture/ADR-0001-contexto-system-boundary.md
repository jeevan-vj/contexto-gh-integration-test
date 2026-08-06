# Contexto system boundary and systems-of-record integration

Status

Accepted

Date

2026-08-06

## Context

Contexto is evolving quickly across connectors, automation, and agentic workflows. Multiple sessions repeatedly revisit whether Contexto should absorb workflow, ticketing, and collaboration responsibilities that already exist in external tools.

The project already defines a product boundary in `AGENTS.md` and `docs/PROBLEM_STATEMENT.md`, but this was not captured as a formal ADR in `docs/architecture/`.

## Problem

Without a formal architecture decision, implementation work can drift toward replacing systems of record instead of integrating with them, causing scope creep, duplicated product surface, and weaker long-term maintainability.

## Decision

Contexto remains a multi-tenant support memory and incident reasoning layer. It integrates with systems of record and does not replace them.

Systems of record that must remain external:

- Jira and Azure DevOps for ticket workflow
- Confluence and SharePoint for authored documentation
- GitHub and Azure Repos for source code
- Slack and Teams for collaboration
- Cursor for coding and implementation execution

Contexto responsibilities:

- Ingest and sync tenant/project-scoped knowledge from external systems
- Preserve incident and support memory over time
- Retrieve similar historical evidence
- Produce cited triage/root-cause/fix-plan/incident-command guidance

## Alternatives Considered

1. Expand Contexto into a full ticketing/workflow product.
2. Expand Contexto into a full collaboration/chat product.
3. Keep Contexto narrowly focused on memory + retrieval + reasoning (selected).

## Trade-offs

Advantages

- Preserves a clear product focus with stronger execution velocity.
- Reduces duplicated feature work against mature external systems.
- Improves integration quality where Contexto has unique leverage (memory, retrieval, cited reasoning).

Disadvantages

- Requires connector and sync quality to remain high.
- Some user demands for in-product workflow features must be declined or deferred.

## Consequences

- New features must be evaluated against this boundary before implementation.
- Roadmap prioritization should favor retrieval quality, connector reliability, tenant safety, and reasoning quality over workflow replacement features.
- ADR conflicts must be raised explicitly before architecture changes are made.

## Related Files

- `AGENTS.md`
- `docs/PROBLEM_STATEMENT.md`
- `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`
- `.cursor/rules/project-goal-guardrails.mdc`

## References

Pull Requests
- N/A (documentation initialization slice)

Issues
- N/A

Documentation
- `docs/PROBLEM_STATEMENT.md`
- `AGENTS.md`
