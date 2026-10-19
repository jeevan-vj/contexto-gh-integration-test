# Reference app deviations policy (Contexto vs Onyx/Jan)

Status

Accepted

Date

2026-08-06

## Context

Contexto uses reference applications (notably Onyx and Jan) and selected architecture write-ups (notably Cerebras Knowledge) to benchmark gaps and identify improvements. Repeated planning sessions often re-run full comparisons from scratch instead of building from a stable set of accepted deviations.

The repository has `docs/CONTEXTO_VS_ONYX_GAP_ANALYSIS.md`, `docs/CEREBRAS_KB_ALIGNMENT.md`, and roadmap entries; this ADR separates accepted vs rejected deviations.

## Problem

Without a durable deviation policy, engineering time is repeatedly spent re-litigating the same comparisons, and implementation intent drifts between "copy reference app behavior" and "optimize for Contexto's own goal."

## Decision

Adopt a delta-based reference policy:

1. Use reference apps to inform direction, not to drive feature parity.
2. Keep accepted deviations explicitly documented and stable.
3. Re-open comparison only for new deltas tied to Contexto's stated goal.

Accepted direction from current analysis:

- Keep Contexto as a memory/reasoning layer, not a broad workflow replacement.
- Keep synthesis as final grounded answer step with citation-first behavior.
- Keep tenant/project isolation as non-negotiable invariant across all integrations.
- Keep connector design focused on reliable ingestion and reconciliation rather than broad UI automation first.
- From Cerebras: adopt hybrid dense+sparse + RRF/IDF, rerank, thread-canonical conversational memory, and source-aware ranking controls when they improve incident recall — documented in `docs/CEREBRAS_KB_ALIGNMENT.md`.
- From Unblocked (2026-10-02): when two evidence items share an issue key or GitHub ref and their `source_updated_at` values differ by at least one hour, label them `freshness=current|older` for synthesis and forbid merging the facts. Labels stay off citation cards. Reference: [`docs/SOURCE_CONFLICTS.md`](../SOURCE_CONFLICTS.md). Code: `backend/app/agents/evidence_conflicts.py`.

Rejected parity goals for now:

- Chasing full connector count parity with Onyx or Glean.
- Glean per-item source ACL (trim chunks to what that user could open in Jira, Slack, or GitHub). Tenant and project walls remain the isolation boundary until a dedicated slice.
- Unblocked as a general "why does this code work" product. Conflict labels apply to incident evidence that shares a key, not to arbitrary code explanation.
- Expanding into full chat/workflow/ticket product surfaces.
- Introducing broad speculative architecture shifts without backlog priority and tests.
- Copying Cerebras employee-directory / open-plugin / Postgres-only vector choices; those conflict with multi-tenant Qdrant + bounded LangGraph.

## Alternatives Considered

1. Always re-run full reference comparison at planning time.
2. Ignore reference apps entirely.
3. Keep a stable deviation ADR and refresh only deltas (selected).

## Trade-offs

Advantages

- Reduces repeated analysis overhead across sessions.
- Improves prioritization clarity by anchoring to accepted constraints.
- Keeps comparisons actionable and aligned to the roadmap.

Disadvantages

- Requires disciplined updates when strategic direction changes.
- Risks stale assumptions if ADR is not maintained alongside roadmap updates.

## Consequences

- Future "compare with reference apps" requests should start from this ADR and only assess changes since last update.
- Significant direction changes from new reference findings must update this ADR and linked roadmap notes.
- Handoff and planning prompts should reference this ADR to avoid starting from zero.

## Related Files

- `docs/CONTEXTO_VS_ONYX_GAP_ANALYSIS.md`
- `docs/CEREBRAS_KB_ALIGNMENT.md`
- `docs/SOURCE_CONFLICTS.md`
- `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`
- `docs/STABILITY_HARDENING_BACKLOG.md`
- `AGENTS.md`

## References

Pull Requests
- N/A (documentation initialization slice)

Issues
- N/A

Documentation
- `docs/CONTEXTO_VS_ONYX_GAP_ANALYSIS.md`
- `docs/CEREBRAS_KB_ALIGNMENT.md`
- `docs/RAG_AND_JAN_IMPROVEMENT_ROADMAP.md`
- [Cerebras — How we built our knowledge base](https://www.cerebras.ai/blog/how-we-built-our-knowledge-base)
