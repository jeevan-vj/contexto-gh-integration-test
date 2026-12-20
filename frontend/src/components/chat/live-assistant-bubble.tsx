"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef } from "react";

import { CitationCard } from "@/components/chat/citation-card";
import { StreamingText } from "@/components/chat/streaming-text";
import { CHAT_PERF_MARKS, markChatPerf } from "@/lib/chat-perf";
import {
  mainChatStreamStore,
  threadChatStreamStore,
  type StreamScope,
} from "@/stores/chat-stream-store";

const AgentTrace = dynamic(
  () => import("./agent-trace").then((module) => ({ default: module.AgentTrace })),
  { ssr: false }
);
const ModeResultPanel = dynamic(
  () => import("./mode-result-panel").then((module) => ({ default: module.ModeResultPanel })),
  { ssr: false }
);

export function LiveAssistantBubble({
  scope = "main",
  onAnswerChange,
}: {
  scope?: StreamScope;
  onAnswerChange?: () => void;
}) {
  const store = scope === "thread" ? threadChatStreamStore : mainChatStreamStore;
  const answer = store((state) => state.answer);
  const loading = store((state) => state.loading);
  const statusMessage = store((state) => state.statusMessage);
  const citations = store((state) => state.citations);
  const confidence = store((state) => state.confidence);
  const agentSteps = store((state) => state.agentSteps);
  const verification = store((state) => state.verification);
  const agentMode = store((state) => state.agentMode);
  const modeSummary = store((state) => state.modeSummary);
  const contextGraphUsed = store((state) => state.contextGraphUsed);
  const contextGraphResultCount = store((state) => state.contextGraphResultCount);
  const contextGraphDegraded = store((state) => state.contextGraphDegraded);
  const contextGraphRootCauses = store((state) => state.contextGraphRootCauses);
  const contextGraphActions = store((state) => state.contextGraphActions);
  const firstPaintMarked = useRef(false);

  useEffect(() => {
    if (answer && !firstPaintMarked.current) {
      firstPaintMarked.current = true;
      markChatPerf(CHAT_PERF_MARKS.firstPaint);
    }
    if (!loading) firstPaintMarked.current = false;
  }, [answer, loading]);

  useEffect(() => {
    if (answer) onAnswerChange?.();
  }, [answer.length, onAnswerChange]);

  if (!answer && !loading) return null;

  return (
    <div className="mb-2 flex w-full gap-4">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-sidebar-border bg-main-bg">
        <span className="text-xs font-bold text-sidebar-text">C</span>
      </div>
      <div className="flex-1 space-y-4 overflow-hidden px-1 text-sm text-sidebar-text">
        {statusMessage && !answer && loading && (
          <p className="mb-2 text-xs text-sidebar-text-muted">{statusMessage}</p>
        )}
        {answer ? (
          <StreamingText text={answer} />
        ) : (
          <div className="flex h-6 items-center gap-1">
            <span className="h-2 w-2 animate-bounce rounded-full bg-sidebar-text-muted" />
            <span className="h-2 w-2 animate-bounce rounded-full bg-sidebar-text-muted delay-150" />
            <span className="h-2 w-2 animate-bounce rounded-full bg-sidebar-text-muted delay-300" />
          </div>
        )}
        {(agentSteps.length > 0 || verification) && (
          <AgentTrace steps={agentSteps} verification={verification} />
        )}
        <ModeResultPanel mode={agentMode} summary={modeSummary} />
        {(contextGraphUsed || contextGraphDegraded) && (
          <div className="space-y-1 text-[11px] text-sidebar-text-muted">
            <span className="inline-flex rounded-full border border-cyan-500/40 bg-cyan-500/10 px-2 py-0.5 font-medium text-cyan-300">
              {contextGraphDegraded
                ? "Context graph unavailable"
                : `Context graph · ${contextGraphResultCount} linked`}
            </span>
            {contextGraphRootCauses.length > 0 && (
              <p>Previous resolution: {contextGraphRootCauses.join("; ")}</p>
            )}
            {contextGraphActions.length > 0 && <p>Approved fix: {contextGraphActions.join("; ")}</p>}
          </div>
        )}
        {citations.length > 0 && (
          <div className="mt-4">
            <div className="mb-2 flex items-center gap-3 text-xs font-semibold uppercase text-sidebar-text-muted">
              <span>Sources</span>
              {confidence != null && (
                <span className="rounded-full bg-blue-600/20 px-2 py-0.5 text-[10px] font-medium normal-case text-blue-300">
                  {Math.round(confidence * 100)}% confidence
                </span>
              )}
            </div>
            <div className="grid gap-2 sm:grid-cols-2 md:grid-cols-3">
              {citations.map((citation, index) => (
                <CitationCard key={`${citation.source_name}-${index}`} citation={citation} />
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
