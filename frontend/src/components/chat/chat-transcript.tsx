"use client";

import { memo, useEffect, useMemo, useRef, useState } from "react";

import { CitationCard } from "@/components/chat/citation-card";
import { MessageBubble } from "@/components/chat/message-bubble";
import {
  ESTIMATED_ROW_HEIGHT,
  MAX_MOUNTED_TRANSCRIPT_ROWS,
  computeTranscriptWindow,
} from "@/lib/transcript-window";
import type { ChatMessageWithThread } from "@/types";

type ChatTranscriptProps = {
  chatHistory: ChatMessageWithThread[];
  onReplyClick: (message: ChatMessageWithThread, selectedText?: string) => void;
  onRegenerate: (message: ChatMessageWithThread) => void;
  onEdit: (message: ChatMessageWithThread) => void;
  editingMessageId: number | null;
  editDraft: string;
  onEditDraftChange: (value: string) => void;
  onEditSubmit: () => void;
  onEditCancel: () => void;
  hasMore?: boolean;
  onLoadOlder?: () => void | Promise<void>;
  scrollContainerRef?: React.RefObject<HTMLElement | null>;
};

const TranscriptRow = memo(function TranscriptRow({
  message,
  index,
  ...actions
}: Omit<
  ChatTranscriptProps,
  "chatHistory" | "editingMessageId" | "editDraft" | "hasMore" | "onLoadOlder" | "scrollContainerRef"
> & {
  message: ChatMessageWithThread;
  index: number;
  editingMessageId: number | null;
  editDraft: string;
}) {
  const [sourcesOpen, setSourcesOpen] = useState(false);
  return (
    <div style={{ contentVisibility: "auto", containIntrinsicSize: `auto ${ESTIMATED_ROW_HEIGHT}px` }}>
      <MessageBubble
        message={message}
        onReplyClick={actions.onReplyClick}
        onRegenerate={message.role === "assistant" ? actions.onRegenerate : undefined}
        onEdit={message.role === "user" ? actions.onEdit : undefined}
        isEditing={actions.editingMessageId === message.id}
        editDraft={actions.editDraft}
        onEditDraftChange={actions.onEditDraftChange}
        onEditSubmit={actions.onEditSubmit}
        onEditCancel={actions.onEditCancel}
      />
      {message.role === "assistant" && message.context_graph_used ? (
        <div className="mb-2 ml-12 space-y-1 text-[11px] text-sidebar-text-muted">
          <span className="inline-flex rounded-full border border-cyan-500/40 bg-cyan-500/10 px-2 py-0.5 font-medium text-cyan-300">
            Context graph · {message.context_graph_result_count ?? 0} linked
          </span>
          {message.context_graph_root_causes?.length ? (
            <p>Previous resolution: {message.context_graph_root_causes.join("; ")}</p>
          ) : null}
          {message.context_graph_actions?.length ? (
            <p>Approved fix: {message.context_graph_actions.join("; ")}</p>
          ) : null}
        </div>
      ) : null}
      {message.role === "assistant" && message.citations?.length ? (
        <div className="mb-4 ml-12 mt-2">
          <button
            type="button"
            onClick={() => setSourcesOpen((open) => !open)}
            className="text-xs font-semibold uppercase text-sidebar-text-muted hover:text-sidebar-text"
          >
            {sourcesOpen
              ? "Hide sources"
              : `${message.citations.length} source${message.citations.length === 1 ? "" : "s"}`}
          </button>
          {sourcesOpen && (
            <div className="mt-2 grid gap-2 sm:grid-cols-2 md:grid-cols-3">
              {message.citations.map((citation, citationIndex) => (
                <CitationCard
                  key={`hist-${index}-${citation.source_name}-${citationIndex}`}
                  citation={citation}
                />
              ))}
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
});

export function ChatTranscript(props: ChatTranscriptProps) {
  const { chatHistory, hasMore, onLoadOlder, scrollContainerRef } = props;
  const [windowRange, setWindowRange] = useState({ start: 0, end: chatHistory.length });
  const loadingOlderRef = useRef(false);

  useEffect(() => {
    const container = scrollContainerRef?.current;
    if (!container) {
      setWindowRange({ start: 0, end: Math.min(chatHistory.length, MAX_MOUNTED_TRANSCRIPT_ROWS) });
      return;
    }

    const update = () => {
      setWindowRange(
        computeTranscriptWindow(chatHistory.length, container.scrollTop, container.clientHeight)
      );
      if (container.scrollTop < 80 && hasMore && onLoadOlder && !loadingOlderRef.current) {
        loadingOlderRef.current = true;
        const previousHeight = container.scrollHeight;
        Promise.resolve(onLoadOlder())
          .catch(() => undefined)
          .finally(() => {
            requestAnimationFrame(() => {
              const delta = container.scrollHeight - previousHeight;
              if (delta > 0) {
                container.scrollTop = container.scrollTop + delta;
              }
              loadingOlderRef.current = false;
            });
          });
      }
    };

    update();
    container.addEventListener("scroll", update, { passive: true });
    return () => container.removeEventListener("scroll", update);
  }, [chatHistory.length, hasMore, onLoadOlder, scrollContainerRef]);

  const { start, end } = windowRange;
  const topSpacer = start * ESTIMATED_ROW_HEIGHT;
  const bottomSpacer = Math.max(0, (chatHistory.length - end) * ESTIMATED_ROW_HEIGHT);
  const visible = useMemo(() => chatHistory.slice(start, end), [chatHistory, start, end]);

  return (
    <>
      {hasMore ? (
        <div className="py-2 text-center text-xs text-sidebar-text-muted">
          Scroll up for older messages
        </div>
      ) : null}
      {topSpacer > 0 ? <div style={{ height: topSpacer }} aria-hidden /> : null}
      {visible.map((message, offset) => {
        const index = start + offset;
        return (
          <TranscriptRow
            key={message.id || `message-${index}`}
            message={message}
            index={index}
            onReplyClick={props.onReplyClick}
            onRegenerate={props.onRegenerate}
            onEdit={props.onEdit}
            editingMessageId={props.editingMessageId}
            editDraft={props.editDraft}
            onEditDraftChange={props.onEditDraftChange}
            onEditSubmit={props.onEditSubmit}
            onEditCancel={props.onEditCancel}
          />
        );
      })}
      {bottomSpacer > 0 ? <div style={{ height: bottomSpacer }} aria-hidden /> : null}
    </>
  );
}
