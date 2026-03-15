"use client";

import { useState } from "react";

import { getApiBaseUrl } from "@/lib/api-client";
import { getToken } from "@/lib/auth";
import type { ChatAttachment, Citation, DonePayload, StreamEvent } from "@/types";

export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
  attachments?: ChatAttachment[];
  citations?: Citation[];
  confidence?: number | null;
};

type SendMessageArgs = {
  message: string;
  tenantId: number;
  projectId?: number | null;
  sessionId?: number | null;
  parentMessageId?: number | null;
  attachments?: ChatAttachment[];
  modelId?: string | null;
};

type StreamState = {
  answer: string;
  citations: Citation[];
  loading: boolean;
  error: string;
  chatHistory: ChatMessage[];
  sessionId: number | null;
  confidence: number | null;
  sendMessage: (args: SendMessageArgs) => Promise<void>;
  sendThreadReply: (args: SendMessageArgs) => Promise<void>;
  clearHistory: () => void;
  setSessionId: (id: number | null) => void;
  loadHistory: (messages: ChatMessage[]) => void;
};

export function useChatStream(): StreamState {
  const [answer, setAnswer] = useState("");
  const [citations, setCitations] = useState<Citation[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([]);
  const [sessionId, setSessionId] = useState<number | null>(null);
  const [confidence, setConfidence] = useState<number | null>(null);

  function clearHistory() {
    setChatHistory([]);
    setAnswer("");
    setCitations([]);
  }

  function loadHistory(messages: ChatMessage[]) {
    setChatHistory(messages);
    setAnswer("");
    setCitations([]);
  }

  async function sendMessage(args: SendMessageArgs) {
    setLoading(true);
    setError("");
    setAnswer("");
    setCitations([]);
    setConfidence(null);

    const userMessage: ChatMessage = { role: "user", content: args.message, attachments: args.attachments };
    const activeSessionId = args.sessionId ?? sessionId;

    const attachmentRefs = (args.attachments ?? []).map((a) => ({
      url: a.url,
      filename: a.filename,
      content_type: a.content_type,
    }));

    try {
      const token = getToken();
      const response = await fetch(`${getApiBaseUrl()}/api/chat`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({
          message: args.message,
          tenant_id: args.tenantId,
          project_id: args.projectId ?? null,
          session_id: activeSessionId,
          parent_message_id: args.parentMessageId ?? null,
          chat_history: activeSessionId ? [] : chatHistory,
          attachments: attachmentRefs,
          model_id: args.modelId ?? null,
        }),
      });

      if (!response.ok || !response.body) {
        setError("Failed to stream response");
        return;
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      let fullAnswer = "";
      
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const events = buffer.split("\n\n");
        buffer = events.pop() || "";

        for (const eventChunk of events) {
          const line = eventChunk.split("\n").find((x) => x.startsWith("data: "));
          if (!line) continue;
          const payload = line.replace("data: ", "");

          try {
            const event = JSON.parse(payload) as StreamEvent;
            if (event.type === "token") {
              fullAnswer += event.payload.text;
              setAnswer((prev) => prev + event.payload.text);
            } else if (event.type === "citation") {
              setCitations((prev) => [...prev, event.payload]);
            } else if (event.type === "done") {
              const doneData = event.payload as DonePayload;
              if (doneData.confidence != null) {
                setConfidence(doneData.confidence);
              }
            }
          } catch {
          }
        }
      }
      
      // After streaming completes, commit messages to history with citations preserved
      if (fullAnswer) {
        setCitations((currentCitations) => {
          setConfidence((currentConfidence) => {
            const assistantMessage: ChatMessage = {
              role: "assistant",
              content: fullAnswer.trim(),
              citations: currentCitations.length > 0 ? [...currentCitations] : undefined,
              confidence: currentConfidence,
            };
            setChatHistory((prev) => {
              // Avoid duplicate append (e.g. from double-submit or React batching)
              const last = prev[prev.length - 1];
              if (
                last?.role === "assistant" &&
                last.content === assistantMessage.content
              ) {
                return prev;
              }
              return [...prev, userMessage, assistantMessage];
            });
            return null;
          });
          return [];
        });
        setAnswer("");
      } else {
        setChatHistory((prev) => [...prev, userMessage]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unexpected error");
    } finally {
      setLoading(false);
    }
  }

  async function sendThreadReply(args: SendMessageArgs) {
    return sendMessage(args);
  }

  return { 
    answer, 
    citations, 
    loading, 
    error, 
    chatHistory, 
    sessionId,
    confidence,
    sendMessage, 
    sendThreadReply,
    clearHistory,
    setSessionId,
    loadHistory,
  };
}
