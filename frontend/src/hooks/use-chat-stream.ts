"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { normalizeAssistantAnswer } from "@/lib/assistant-answer";
import { streamChatRun } from "@/lib/chat-stream-client";
import { cancelChatRun, getApiBaseUrl } from "@/lib/api-client";
import { getToken } from "@/lib/auth";
import { CHAT_PERF_MARKS, markChatPerf } from "@/lib/chat-perf";
import { buildChatRequestBody } from "@/lib/chat-request";
import { appendTurnMessages, unfinishedTurnMessages, type RunIdentity } from "@/lib/chat-turn";
import { createStreamFlushScheduler } from "@/lib/stream-flush-scheduler";
import { useChatSessionStore } from "@/hooks/use-chat-session-store";
import { useThreadStore } from "@/hooks/use-thread-store";
import {
  mainChatStreamStore,
  threadChatStreamStore,
  type ChatMessage,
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

export type { ChatMessage };

const EMPTY_CITATIONS: Citation[] = [];
const EMPTY_AGENT_STEPS: AgentStep[] = [];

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
  resumeRun: (runId: string, assistantMessageId: number) => Promise<void>;
  stopGeneration: () => void;
  clearHistory: () => void;
  setSessionId: (id: number | null) => void;
  loadHistory: (messages: ChatMessage[] | ChatMessageWithThread[]) => void;
};

/** One answer being read from the server, either just sent or reattached after a reload. */
type RunTurn = {
  userMessage: ChatMessage;
  /** The user row is already on screen (reattach). Regenerate and edit remove it first, so they re-append it. */
  skipUser: boolean;
  parentMessageId?: number | null;
  run: RunIdentity | null;
  openFirst: (signal: AbortSignal) => Promise<Response>;
};

function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

function openRunEvents(runId: string, after: number, signal: AbortSignal): Promise<Response> {
  return fetch(`${getApiBaseUrl()}/api/chat/runs/${encodeURIComponent(runId)}/events?after=${after}`, {
    headers: authHeaders(),
    signal,
  });
}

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
  const activeRunRef = useRef<string | null>(null);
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
    const runId = activeRunRef.current;
    if (runId) {
      void cancelChatRun(runId).catch((err) => console.warn("Chat run cancel failed", err));
    }
    abortRef.current?.abort();
    abortRef.current = null;
    flushSchedulerRef.current.flushSync();
    streamStore.getState().setLoading(false);
    streamStore.getState().setStatusMessage("");
    markChatPerf(CHAT_PERF_MARKS.cancel);
  }, [streamStore]);

  function beginTurn(): AbortController {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    flushSchedulerRef.current.cancel();
    streamStore.getState().resetStreamFields();
    streamStore.getState().setLoading(true);
    return controller;
  }

  async function consumeRun(turn: RunTurn, controller: AbortController) {
    let fullAnswer = "";
    let streamCitations: Citation[] = [];
    const donePayloadRef: { current: DonePayload | null } = { current: null };
    let streamError: string | null = null;
    let streamErrorRetryable = true;
    let interrupted = false;
    let run = turn.run;
    let firstToken = true;
    activeRunRef.current = run?.runId ?? null;

    const keepUnfinishedTurn = (status: "interrupted" | "failed", retryable?: boolean) => {
      flushSchedulerRef.current.cancel();
      const store = streamStore.getState();
      store.setChatHistory(
        appendTurnMessages(
          store.chatHistory,
          unfinishedTurnMessages({
            userMessage: turn.userMessage,
            partialAnswer: fullAnswer ? normalizeAssistantAnswer(fullAnswer).trim() : "",
            status,
            run,
            skipUser: turn.skipUser,
            retryable,
          })
        )
      );
      store.setAnswer("");
      store.setCitations([]);
    };

    try {
      await streamChatRun({
        signal: controller.signal,
        open: ({ attempt, after }) => {
          if (attempt === 0) return turn.openFirst(controller.signal);
          if (!run) return Promise.reject(new Error("The answer stream dropped before the run started."));
          return openRunEvents(run.runId, after, controller.signal);
        },
        callbacks: {
          onRunStarted: (payload) => {
            run = {
              runId: payload.run_id,
              userMessageId: payload.user_message_id,
              assistantMessageId: payload.assistant_message_id,
            };
            activeRunRef.current = payload.run_id;
            markChatPerf(CHAT_PERF_MARKS.firstByte);
          },
          onSnapshot: (payload) => {
            fullAnswer = payload.content;
            streamCitations = payload.citations;
            flushSchedulerRef.current.dropPendingTokens();
            streamStore.getState().setAnswer(payload.content);
            streamStore.getState().setCitations(payload.citations);
          },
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
          onRunInterrupted: () => {
            interrupted = true;
          },
          onError: (payload) => {
            streamError = payload.message || payload.code;
            streamErrorRetryable = payload.retryable !== false;
            flushSchedulerRef.current.flushSync();
            streamStore.getState().setError(streamError);
            streamStore.getState().setStatusMessage("");
          },
          onParseWarning: (line, err) => {
            console.warn("SSE parse warning", line, err);
          },
        },
      });

      if (streamError) {
        keepUnfinishedTurn("failed", streamErrorRetryable);
        return;
      }
      if (interrupted) {
        keepUnfinishedTurn("interrupted");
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
          id: donePayload?.assistant_message_id ?? run?.assistantMessageId ?? undefined,
          created_at: donePayload?.assistant_created_at ?? undefined,
          citations: streamCitations.length > 0 ? streamCitations : undefined,
          confidence: donePayload?.confidence ?? null,
          agent_mode: donePayload?.agent_mode ?? null,
          mode_summary: donePayload?.mode_summary ?? null,
          agent_steps: donePayload?.agent_steps,
          verification: donePayload?.verification ?? null,
          context_graph_used: donePayload?.context_graph_used,
          context_graph_result_count: donePayload?.context_graph_result_count,
          context_graph_root_causes: donePayload?.context_graph_root_causes,
          context_graph_actions: donePayload?.context_graph_actions,
          answer_revised: donePayload?.answer_revised,
          status: "completed",
          run_id: donePayload?.run_id ?? run?.runId,
          parent_message_id: turn.parentMessageId,
        };
        const persistedUser: ChatMessage = {
          ...turn.userMessage,
          id: donePayload?.user_message_id ?? undefined,
          created_at: donePayload?.user_created_at ?? undefined,
          parent_message_id: turn.parentMessageId,
        };
        const appendedMessages = turn.skipUser ? [assistantMessage] : [persistedUser, assistantMessage];
        const store = streamStore.getState();
        store.setChatHistory(appendTurnMessages(store.chatHistory, appendedMessages));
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
      } else if (!turn.skipUser) {
        streamStore.getState().appendHistoryMessages([turn.userMessage]);
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        if (abortRef.current === controller || abortRef.current === null) {
          keepUnfinishedTurn("interrupted");
        }
        return;
      }
      streamStore.getState().setError(err instanceof Error ? err.message : "Unexpected error");
      if (run) keepUnfinishedTurn("failed", true);
    } finally {
      flushSchedulerRef.current.flushSync();
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
      if (run && activeRunRef.current === run.runId) {
        activeRunRef.current = null;
      }
      streamStore.getState().setLoading(false);
      streamStore.getState().setStatusMessage("");
    }
  }

  async function sendMessage(args: SendMessageArgs) {
    const controller = beginTurn();
    markChatPerf(CHAT_PERF_MARKS.send);

    if (args.historyOverride) {
      streamStore.getState().setChatHistory(args.historyOverride);
    }

    const body = JSON.stringify(
      buildChatRequestBody({
        message: args.message,
        scopeMode: args.scopeMode ?? "scoped",
        tenantId: args.tenantId,
        projectId: args.projectId,
        sessionId: args.sessionId ?? sessionId,
        parentMessageId: args.parentMessageId,
        chatHistory: streamStore.getState().chatHistory,
        attachments: (args.attachments ?? []).map((a) => ({
          url: a.url,
          filename: a.filename,
          content_type: a.content_type,
        })),
        modelId: args.modelId,
        agentMode: args.agentMode,
        researchMode: args.researchMode,
        webSearch: args.webSearch,
        regenerateAssistantMessageId: args.regenerateAssistantMessageId,
        editUserMessageId: args.editUserMessageId,
      })
    );

    await consumeRun(
      {
        userMessage: { role: "user", content: args.message, attachments: args.attachments },
        skipUser: false,
        parentMessageId: args.parentMessageId,
        run: null,
        openFirst: (signal) =>
          fetch(`${getApiBaseUrl()}/api/chat`, {
            method: "POST",
            headers: { "Content-Type": "application/json", ...authHeaders() },
            body,
            signal,
          }),
      },
      controller
    );
  }

  /** Reattach to a run still streaming on the server (reload, second tab) and continue it in the live bubble. */
  async function resumeRun(runId: string, assistantMessageId: number) {
    if (activeRunRef.current === runId) return;
    const controller = beginTurn();
    const store = streamStore.getState();
    store.setChatHistory(store.chatHistory.filter((message) => message.id !== assistantMessageId));
    await consumeRun(
      {
        userMessage: { role: "user", content: "" },
        skipUser: true,
        run: { runId, userMessageId: null, assistantMessageId },
        openFirst: (signal) => openRunEvents(runId, 0, signal),
      },
      controller
    );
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
    resumeRun,
    stopGeneration,
    clearHistory,
    setSessionId,
    loadHistory,
  };
}
