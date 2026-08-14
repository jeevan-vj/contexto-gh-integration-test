"use client";

import { useMemo } from "react";
import { ChatMarkdown } from "@/components/chat/chat-markdown";
import { CitationCard } from "@/components/chat/citation-card";
import { extractBriefingFinalAnswer } from "@/lib/briefing-run";
import type { BriefingRun } from "@/types";

export function BriefingRunDetail({ run }: { run: BriefingRun }) {
  const { answer, citations, confidence } = useMemo(
    () => extractBriefingFinalAnswer(run),
    [run]
  );

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between text-xs text-main-text-muted">
        <span className="uppercase tracking-wide">{run.status}</span>
        <span>
          {new Date(run.window_start).toLocaleString()} →{" "}
          {new Date(run.window_end).toLocaleString()}
        </span>
      </div>
      {confidence != null && (
        <div className="text-xs text-main-text-muted">Confidence: {confidence.toFixed(2)}</div>
      )}
      <div className="rounded-md border border-main-border bg-main-bg/40 p-3">
        <ChatMarkdown text={answer} />
      </div>
      {citations.length > 0 && (
        <div className="grid gap-2 sm:grid-cols-2">
          {citations.map((citation, idx) => (
            <CitationCard key={`${citation.source_name}-${idx}`} citation={citation} />
          ))}
        </div>
      )}
      {run.error_message && (
        <div className="rounded-md border border-red-500/40 bg-red-500/10 p-2 text-sm text-red-300">
          {run.error_message}
        </div>
      )}
    </div>
  );
}
