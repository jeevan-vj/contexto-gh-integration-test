"use client";

import { FormEvent, useState } from "react";

import { CitationCard } from "@/components/chat/citation-card";
import { MessageBubble } from "@/components/chat/message-bubble";
import { StreamingText } from "@/components/chat/streaming-text";
import { useChatStream } from "@/hooks/use-chat-stream";
import { useTenantContext } from "@/hooks/use-tenant-context";

export function ChatInterface() {
  const { tenantId, projectId } = useTenantContext();
  const [message, setMessage] = useState("");
  const [history, setHistory] = useState<string[]>([]);
  const { answer, citations, loading, error, sendMessage } = useChatStream();

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!message.trim() || !tenantId) return;

    const userMessage = message;
    setHistory((prev) => [...prev, userMessage]);
    setMessage("");

    await sendMessage({ message: userMessage, tenantId, projectId });
  }

  return (
    <div className="flex h-full flex-col gap-4">
      <div className="flex flex-1 flex-col gap-3 overflow-y-auto rounded border border-slate-200 bg-slate-50 p-3">
        {history.map((item, i) => (
          <MessageBubble key={`${item}-${i}`} role="user" text={item} />
        ))}

        {answer ? (
          <div className="self-start max-w-4xl rounded border border-slate-200 bg-white p-3">
            <StreamingText text={answer} />
          </div>
        ) : null}

        {citations.length > 0 ? (
          <div className="grid gap-2 md:grid-cols-2">
            {citations.map((citation, idx) => (
              <CitationCard key={`${citation.source_name}-${idx}`} citation={citation} />
            ))}
          </div>
        ) : null}
      </div>

      <form onSubmit={onSubmit} className="flex gap-2">
        <input
          className="flex-1 rounded border border-slate-300 bg-white px-3 py-2 text-sm"
          placeholder="Ask a troubleshooting question..."
          value={message}
          onChange={(e) => setMessage(e.target.value)}
        />
        <button className="rounded bg-slate-900 px-4 py-2 text-sm text-white disabled:cursor-not-allowed disabled:opacity-60" type="submit" disabled={loading || !tenantId}>
          {loading ? "Thinking..." : "Send"}
        </button>
      </form>

      {error ? <p className="text-sm text-red-600">{error}</p> : null}
    </div>
  );
}
