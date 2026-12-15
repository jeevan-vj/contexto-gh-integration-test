"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { normalizeAssistantAnswer } from "@/lib/assistant-answer";
import { readChatSseStream } from "@/lib/chat-stream-client";
import { getApiBaseUrl } from "@/lib/api-client";
import { getToken } from "@/lib/auth";
import { CHAT_PERF_MARKS, markChatPerf } from "@/lib/chat-perf";
import { buildChatRequestBody } from "@/lib/chat-request";
import { createStreamFlushScheduler } from "@/lib/stream-flush-scheduler";
import { useChatSessionStore } from "@/hooks/use-chat-session-store";
import { useThreadStore } from "@/hooks/use-thread-store";
import {
  mainChatStreamStore,
  threadChatStreamStore,
  type StreamScope,
} from "@/stores/chat-stream-store";
import type {
  AgentMode,
  AgentStep,
  ChatAttachment,
  Citation,
  ChatMessageWithThread,
  DonePayload,
  Verification,
} from "@/types";

const EMPTY_CITATIONS: Citation[] = [];
const EMPTY_AGENT_STEPS: AgentStep[] = [];

export type ChatMessage = {
  id?: number;
  role: "user" | "assistant";
  content: string;
  attachments?: ChatAttachment[];
  citations?: Citation[];
  confidence?: number | null;
  agent_mode?: AgentMode | null;
  mode_summary?: Record<string, unknown> | null;
  agent_steps?: AgentStep[];
  verification?: Verification | null;
  parent_message_id?: number | null;
  reply_count?: number;
  created_at?: string;
};

type SendMessageArgs = {
  message: string;
  scopeMode?: "scoped" | "all_authorized";
  tenantId?: number | null;
  projectId?: number | null;
  sessionId?: number | null;
  parentMessageId?: number | null;
  attachments?: ChatAttachment[];
  modelId?: string | null;
  agentMode?: AgentMode;
  researchMode?: boolean;
  webSearch?: boolean;
  regenerateAssistantMessageId?: number | null;
  editUserMessageId?: number | null;
  /** Replace in-memory history before send (regenerate/edit without waiting for refresh). */
  historyOverride?: ChatMessage[];
};

type StreamState = {
  answer: string;
  citations: Citation[];
  loading: boolean;
  error: string;
  statusMessage: string;
  chatHistory: ChatMessage[];
  sessionId: number | null;
  confidence: number | null;
  agentMode: AgentMode | null;
  modeSummary: Record<string, unknown> | null;
  agentSteps: AgentStep[];
  verification: Verification | null;
  sendMessage: (args: SendMessageArgs) => Promise<void>;
  sendThreadReply: (args: SendMessageArgs) => Promise<void>;
  stopGeneration: () => void;
  clearHistory: () => void;
  setSessionId: (id: number | null) => void;
  loadHistory: (messages: ChatMessage[] | ChatMessageWithThread[]) => void;
};

export function useChatStream({
  scope = "main",
  reactive = "all",
}: {
  scope?: StreamScope;
  reactive?: "all" | "shell";
} = {}): StreamState {
  const streamStore = scope === "thread" ? threadChatStreamStore : mainChatStreamStore;
  const answer = streamStore((state) => (reactive === "all" ? state.answer : ""));
  const citations = streamStore((state) => (reactive === "all" ? state.citations : EMPTY_CITATIONS));
  const loading = streamStore((state) => state.loading);
  const error = streamStore((state) => state.error);
  const statusMessage = streamStore((state) => (reactive === "all" ? state.statusMessage : ""));
  const chatHistory = streamStore((state) => state.chatHistory);
  const confidence = streamStore((state) => (reactive === "all" ? state.confidence : null));
  const agentMode = streamStore((state) => (reactive === "all" ? state.agentMode : null));
  const modeSummary = streamStore((state) => (reactive === "all" ? state.modeSummary : null));
  const agentSteps = streamStore((state) => (reactive === "all" ? state.agentSteps : EMPTY_AGENT_STEPS));
  const verification = streamStore((state) => (reactive === "all" ? state.verification : null));
  const [sessionId, setSessionId] = useState<number | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const flushSchedulerRef = useRef(
    createStreamFlushScheduler((delta) => {
      const store = streamStore.getState();
      if (delta.tokens) store.appendAnswer(delta.tokens);
      if (delta.citations?.length) store.setCitations([...store.citations, ...delta.citations]);
      if (delta.statusMessage !== undefined) store.setStatusMessage(delta.statusMessage);
      if (delta.agentSteps?.length) store.applyDoneMetadata({ agent_steps: [...store.agentSteps, ...delta.agentSteps] });
    })
  );

  useEffect(() => {
    return () => {
      flushSchedulerRef.current.cancel();
      abortRef.current?.abort();
    };
  }, []);

  const clearHistory = useCallback(() => streamStore.getState().clearStream(), [streamStore]);

  const loadHistory = useCallback(
    (messages: ChatMessage[] | ChatMessageWithThread[]) => streamStore.getState().loadHistory(messages),
    [streamStore]
  );

  const stopGeneration = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    flushSchedulerRef.current.flushSync();
    streamStore.getState().setLoading(false);
    streamStore.getState().setStatusMessage("");
    markChatPerf(CHAT_PERF_MARKS.cancel);
  }, [streamStore]);

  async function sendMessage(args: SendMessageArgs) {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    flushSchedulerRef.current.cancel();
    streamStore.getState().resetStreamFields();
    streamStore.getState().setLoading(true);
    markChatPerf(CHAT_PERF_MARKS.send);

    if (args.historyOverride) {
      streamStore.getState().setChatHistory(args.historyOverride);
    }

    const userMessage: ChatMessage = {
      role: "user",
      content: args.message,
      attachments: args.attachments,
    };
    const activeSessionId = args.sessionId ?? sessionId;
    const skipUserInHistory = Boolean(
      args.regenerateAssistantMessageId || args.editUserMessageId
    );

    const attachmentRefs = (args.attachments ?? []).map((a) => ({
      url: a.url,
      filename: a.filename,
      content_type: a.content_type,
    }));

    let fullAnswer = "";
    let streamCitations: Citation[] = [];
    const donePayloadRef: { current: DonePayload | null } = { current: null };
    let streamError: string | null = null;
    let firstToken = true;

    try {
      const token = getToken();
      const response = await fetch(`${getApiBaseUrl()}/api/chat`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify(
          buildChatRequestBody({
            message: args.message,
            scopeMode: args.scopeMode ?? "scoped",
            tenantId: args.tenantId,
            projectId: args.projectId,
            sessionId: activeSessionId,
            parentMessageId: args.parentMessageId,
            chatHistory: streamStore.getState().chatHistory,
            attachments: attachmentRefs,
            modelId: args.modelId,
            agentMode: args.agentMode,
            researchMode: args.researchMode,
            webSearch: args.webSearch,
            regenerateAssistantMessageId: args.regenerateAssistantMessageId,
            editUserMessageId: args.editUserMessageId,
          })
        ),
        signal: controller.signal,
      });
      if (!response.ok) {
        throw new Error(await response.text() || `Request failed: ${response.status}`);
      }
      markChatPerf(CHAT_PERF_MARKS.firstByte);

      await readChatSseStream(
        response,
        {
          onToken: (text) => {
            fullAnswer += text;
            if (firstToken) {
              firstToken = false;
              markChatPerf(CHAT_PERF_MARKS.firstToken);
            }
            flushSchedulerRef.current.enqueue({ tokens: text });
          },
          onCitation: (citation) => {
            streamCitations = [...streamCitations, citation];
            flushSchedulerRef.current.enqueue({ citations: [citation] });
          },
          onDone: (payload) => {
            donePayloadRef.current = payload;
            flushSchedulerRef.current.flushSync();
            streamStore.getState().applyDoneMetadata(payload);
            markChatPerf(CHAT_PERF_MARKS.done);
          },
          onAgentStep: (payload) => {
            flushSchedulerRef.current.enqueue({ agentSteps: [payload] });
          },
          onStatus: (payload) => {
            flushSchedulerRef.current.enqueue({ statusMessage: payload.message ?? payload.stage });
          },
          onAnswerReset: () => {
            fullAnswer = "";
            flushSchedulerRef.current.dropPendingTokens();
            streamStore.getState().setAnswer("");
            flushSchedulerRef.current.enqueue({ statusMessage: "Re-checking evidence…" });
          },
          onError: (payload) => {
            streamError = payload.message || payload.code;
            flushSchedulerRef.current.flushSync();
            streamStore.getState().setError(streamError);
            streamStore.getState().setStatusMessage("");
          },
          onParseWarning: (line, err) => {
            console.warn("SSE parse warning", line, err);
          },
        },
        controller.signal
      );

      if (streamError) {
        return;
      }

      const donePayload = donePayloadRef.current;
      const savedAnswer = donePayload?.answer?.trim() ?? "";
      const visibleAnswer = savedAnswer || fullAnswer;
      if (visibleAnswer) {
        const normalizedAnswer = normalizeAssistantAnswer(visibleAnswer).trim();
        const assistantMessage: ChatMessage = {
          role: "assistant",
          content: normalizedAnswer,
          id: donePayload?.assistant_message_id ?? undefined,
          created_at: donePayload?.assistant_created_at ?? undefined,
          citations: streamCitations.length > 0 ? streamCitations : undefined,
          confidence: donePayload?.confidence ?? null,
          agent_mode: donePayload?.agent_mode ?? null,
          mode_summary: donePayload?.mode_summary ?? null,
          agent_steps: donePayload?.agent_steps,
          verification: donePayload?.verification ?? null,
          parent_message_id: args.parentMessageId,
        };
        const persistedUser: ChatMessage = {
          ...userMessage,
          id: donePayload?.user_message_id ?? undefined,
          created_at: donePayload?.user_created_at ?? undefined,
          parent_message_id: args.parentMessageId,
        };
        const appendedMessages = skipUserInHistory ? [assistantMessage] : [persistedUser, assistantMessage];
        const store = streamStore.getState();
        store.setChatHistory((() => {
          const prev = store.chatHistory;
          const last = prev[prev.length - 1];
          if (last?.role === "assistant" && last.content === assistantMessage.content) {
            return prev;
          }
          return [...prev, ...appendedMessages];
        })());
        if (donePayload) {
          useChatSessionStore.getState().applyDoneSessionUpdate(
            donePayload,
            appendedMessages.filter((message): message is ChatMessageWithThread => message.id != null).map((message) => ({
              ...message,
              id: message.id!,
              created_at: message.created_at ?? new Date().toISOString(),
              parent_message_id: message.parent_message_id ?? null,
              reply_count: message.reply_count ?? 0,
            }))
          );
          if (scope === "thread" && assistantMessage.id != null) {
            useThreadStore.getState().addReply({
              ...assistantMessage,
              id: assistantMessage.id,
              created_at: assistantMessage.created_at ?? new Date().toISOString(),
              parent_message_id: assistantMessage.parent_message_id ?? null,
              reply_count: 0,
            });
          }
        }
        store.setAnswer("");
        store.setCitations([]);
      } else if (!skipUserInHistory) {
        streamStore.getState().appendHistoryMessages([userMessage]);
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      streamStore.getState().setError(err instanceof Error ? err.message : "Unexpected error");
    } finally {
      flushSchedulerRef.current.flushSync();
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
      streamStore.getState().setLoading(false);
      streamStore.getState().setStatusMessage("");
    }
  }

  const sendThreadReply = useCallback((args: SendMessageArgs) => sendMessage(args), [sendMessage]);

  return {
    answer,
    citations,
    loading,
    error,
    statusMessage,
    chatHistory,
    sessionId,
    confidence,
    agentMode,
    modeSummary,
    agentSteps,
    verification,
    sendMessage,
    sendThreadReply,
    stopGeneration,
    clearHistory,
    setSessionId,
    loadHistory,
  };
}
