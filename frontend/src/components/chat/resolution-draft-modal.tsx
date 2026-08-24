"use client";

import { useState } from "react";

import type { SessionResolutionDraft } from "@/lib/api-client";

function asLines(value: unknown): string {
  if (Array.isArray(value)) {
    return value
      .map((item) => (typeof item === "string" ? item : JSON.stringify(item)))
      .join("\n");
  }
  if (value == null) return "";
  return String(value);
}

function parseLines(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

export function ResolutionDraftModal({
  draft,
  saving,
  error,
  onCancel,
  onApprove,
}: {
  draft: SessionResolutionDraft;
  saving: boolean;
  error: string;
  onCancel: () => void;
  onApprove: (next: SessionResolutionDraft) => void;
}) {
  const [problem, setProblem] = useState(draft.problem);
  const [environment, setEnvironment] = useState(draft.environment);
  const [symptoms, setSymptoms] = useState(asLines(draft.symptoms));
  const [rootCauses, setRootCauses] = useState(asLines(draft.root_causes));
  const [fixSteps, setFixSteps] = useState(asLines(draft.fix_steps));
  const [issueKey, setIssueKey] = useState(draft.issue_key);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-sidebar-border bg-main-bg p-5 shadow-2xl">
        <h2 className="text-lg font-semibold text-sidebar-text">Review resolution before saving</h2>
        <p className="mt-1 text-xs text-sidebar-text-muted">
          Nothing is added to memory until you approve. Citations stay attached as evidence.
        </p>
        <div className="mt-4 grid gap-3">
          <label className="grid gap-1 text-xs font-medium text-sidebar-text-muted">
            Issue key
            <input
              value={issueKey}
              onChange={(event) => setIssueKey(event.target.value)}
              className="rounded-lg border border-input-border bg-transparent px-3 py-2 text-sm text-sidebar-text"
            />
          </label>
          <label className="grid gap-1 text-xs font-medium text-sidebar-text-muted">
            Problem
            <textarea
              value={problem}
              onChange={(event) => setProblem(event.target.value)}
              rows={3}
              className="rounded-lg border border-input-border bg-transparent px-3 py-2 text-sm text-sidebar-text"
            />
          </label>
          <label className="grid gap-1 text-xs font-medium text-sidebar-text-muted">
            Environment
            <input
              value={environment}
              onChange={(event) => setEnvironment(event.target.value)}
              className="rounded-lg border border-input-border bg-transparent px-3 py-2 text-sm text-sidebar-text"
            />
          </label>
          <label className="grid gap-1 text-xs font-medium text-sidebar-text-muted">
            Symptoms (one per line)
            <textarea
              value={symptoms}
              onChange={(event) => setSymptoms(event.target.value)}
              rows={2}
              className="rounded-lg border border-input-border bg-transparent px-3 py-2 text-sm text-sidebar-text"
            />
          </label>
          <label className="grid gap-1 text-xs font-medium text-sidebar-text-muted">
            Root causes (one per line)
            <textarea
              value={rootCauses}
              onChange={(event) => setRootCauses(event.target.value)}
              rows={2}
              className="rounded-lg border border-input-border bg-transparent px-3 py-2 text-sm text-sidebar-text"
            />
          </label>
          <label className="grid gap-1 text-xs font-medium text-sidebar-text-muted">
            Fix steps (one per line)
            <textarea
              value={fixSteps}
              onChange={(event) => setFixSteps(event.target.value)}
              rows={3}
              className="rounded-lg border border-input-border bg-transparent px-3 py-2 text-sm text-sidebar-text"
            />
          </label>
          <p className="text-xs text-sidebar-text-muted">
            {draft.evidence_chunk_ids.length} evidence chunk{draft.evidence_chunk_ids.length === 1 ? "" : "s"} ·{" "}
            {draft.citations.length} citation{draft.citations.length === 1 ? "" : "s"}
          </p>
          {error ? <p className="text-xs text-red-400">{error}</p> : null}
        </div>
        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            disabled={saving}
            className="rounded-full border border-sidebar-border px-3 py-1.5 text-xs text-sidebar-text-muted hover:bg-sidebar-hover disabled:opacity-60"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={saving}
            onClick={() =>
              onApprove({
                ...draft,
                issue_key: issueKey,
                problem,
                environment,
                symptoms: parseLines(symptoms),
                root_causes: parseLines(rootCauses).map((title) => ({ title })),
                fix_steps: parseLines(fixSteps).map((title) => ({ title })),
              })
            }
            className="rounded-full border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/20 disabled:opacity-60"
          >
            {saving ? "Publishing..." : "Approve & Save to Memory"}
          </button>
        </div>
      </div>
    </div>
  );
}
