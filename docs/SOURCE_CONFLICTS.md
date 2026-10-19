# When two sources disagree on the same incident

Content type: reference.

Goal: explain when synthesis marks one source current and another older, and when it leaves both unlabeled.

Date: 2026-10-02. Slice: UG-1.

Synthesis can see a Slack note and a newer ticket for the same incident. Recency decay may rank the ticket higher. It does not stop the model from blending the two facts. Before the prompt is built, Contexto labels that pair. The label is `freshness`, and the value is `current` or `older`.

This pass always runs. It is not a retrieval profile flag.

## What the model receives

`_build_evidence_with_ids` copies `source_updated_at` from the chunk payload onto each evidence item. The value is Unix seconds, written at ingest by `versioned_upsert`. `annotate_source_conflicts` then sets `freshness` only when the rules below match.

A labeled item looks like this:

```json
{
  "id": "new-ticket",
  "source_name": "HB-9104-eom-pend-ack.md",
  "source_type": "jira_issue",
  "issue_key": "HB-9104",
  "source_updated_at": 1700086400,
  "freshness": "current",
  "source_url": "https://example.test/new-ticket"
}
```

`freshness` stays on the evidence payload. `_build_citations_from_ids` does not copy it onto citation cards. `source_url` still does.

If the winning group key is missing from `issue_key`, the annotator writes that key onto the evidence item. An existing `issue_key` is left as stored.

## When a pair is labeled

Two evidence items are a conflict only when all of these are true:

- They share an issue key or a GitHub ref.
- Both have `source_updated_at`.
- The timestamps differ by at least 3600 seconds (one hour).

The newer timestamp is `current`. Every older timestamp in that group is `older`.

Keys come from:

- `issue_key` already on the evidence item
- Jira-style keys in `source_name` or the snippet, such as `HB-9104`
- GitHub refs in that same text, such as `harbour/payments#441`
- `repo` plus `pr_number` or `issue_number` on a GitHub evidence item

An item can match more than one group. The group with the larger time gap supplies `freshness`.

These pairs stay unlabeled:

- Timestamps are equal, or the gap is under one hour.
- The texts do not share a key or a GitHub ref.
- Only one item in the group has a timestamp. The undated sibling is not called older, and the dated item is not called current.

Example. A Slack message named `slack/incidents/HB-9104` is a day older than a Jira issue whose `issue_key` is `HB-9104`. Slack is `older`. The ticket is `current`.

Example. Pull request `harbour/payments#441` is one hour newer than a ticket whose text says `harbour/payments#441`. The pull request is `current`. The ticket is `older`. They share the GitHub ref, even when the ticket’s own key is `HB-4412`.

## What the answer is told to do

The synthesis system prompt has a source-conflict block. When both labels are present, the model must:

- State the current item’s fact and cite that item’s id.
- State that the older item is stale and cite that item’s id.
- Keep the two facts separate.

If `freshness` is absent, the prompt tells the model not to guess which source is newer.

The tests check the labels and that instruction. They do not check that a given model obeys the instruction. See `backend/tests/test_evidence_conflicts.py`.

## What this does not do

- It does not change retrieval rank. Rank decay is R8, `apply_recency_decay` in `backend/app/agents/ranking.py`. Documents and code use a half-life of 0, so decay never down-ranks them. Conflict labels still apply if they share a key and a timestamp gap.
- It does not detect a disagreement that has no shared issue key or GitHub ref. A runbook that says “15 minutes” and code that says “60 minutes” stay unlabeled unless both name the same key.
- It does not drop a chunk because the reader lacks access in Jira, Slack, or GitHub. Tenant and project filters still apply. Per-item source permissions are rejected for this slice in [ADR-0002](architecture/ADR-0002-reference-app-deviations.md).
- It does not call another model to decide which text is true.

## Where the code lives

The implementation is split across three files:

- `backend/app/agents/evidence_conflicts.py`: grouping and `freshness`
- `backend/app/agents/synthesis.py`: copies `source_updated_at`, calls the annotator, adds the prompt block
- `backend/tests/test_evidence_conflicts.py`: the cases above
