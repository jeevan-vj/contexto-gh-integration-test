"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { normalizeAssistantAnswer } from "@/lib/assistant-answer";
import { readChatSseStream } from "@/lib/chat-stream-client";
import { getApiBaseUrl } from "@/lib/api-client";
import { getToken } from "@/lib/auth";
import { buildChatRequestBody } from "@/lib/chat-request";
import type {
  AgentMode,
  AgentStep,
  ChatAttachment,
  Citation,
  ChatMessageWithThread,
  Verification,
} from "@/types";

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

export function useChatStream(): StreamState {
  const [answer, setAnswer] = useState("");
  const [citations, setCitations] = useState<Citation[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [statusMessage, setStatusMessage] = useState("");
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([]);
  const [sessionId, setSessionId] = useState<number | null>(null);
  const [confidence, setConfidence] = useState<number | null>(null);
  const [agentMode, setAgentMode] = useState<AgentMode | null>(null);
  const [modeSummary, setModeSummary] = useState<Record<string, unknown> | null>(null);
  const [agentSteps, setAgentSteps] = useState<AgentStep[]>([]);
  const [verification, setVerification] = useState<Verification | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const bufferRef = useRef("");
  const rafRef = useRef<number | null>(null);

  const cancelTokenFlush = useCallback(() => {
    if (rafRef.current != null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
  }, []);

  const flushTokenBuffer = useCallback(() => {
    rafRef.current = null;
    const chunk = bufferRef.current;
    if (!chunk) return;
    bufferRef.current = "";
    setAnswer((prev) => prev + chunk);
  }, []);

  const flushTokenBufferSync = useCallback(() => {
    cancelTokenFlush();
    flushTokenBuffer();
  }, [cancelTokenFlush, flushTokenBuffer]);

  const scheduleTokenFlush = useCallback(() => {
    if (rafRef.current == null) {
      rafRef.current = requestAnimationFrame(flushTokenBuffer);
    }
  }, [flushTokenBuffer]);

  useEffect(() => {
    return () => {
      cancelTokenFlush();
      abortRef.current?.abort();
    };
  }, [cancelTokenFlush]);

  function clearHistory() {
    setChatHistory([]);
    setAnswer("");
    setCitations([]);
    setStatusMessage("");
    setAgentMode(null);
    setModeSummary(null);
    setAgentSteps([]);
    setVerification(null);
  }

  function loadHistory(messages: ChatMessage[] | ChatMessageWithThread[]) {
    const mapped: ChatMessage[] = messages.map((m) => ({
      id: "id" in m ? m.id : undefined,
      role: m.role,
      content: normalizeAssistantAnswer(m.content),
      attachments: "attachments" in m ? m.attachments : undefined,
      citations: "citations" in m && m.citations?.length ? m.citations : undefined,
      confidence: "confidence" in m ? m.confidence : undefined,
      agent_mode: "agent_mode" in m ? m.agent_mode : undefined,
      mode_summary: "mode_summary" in m ? m.mode_summary : undefined,
      agent_steps: "agent_steps" in m ? m.agent_steps : undefined,
      verification: "verification" in m ? (m.verification ?? null) : undefined,
      parent_message_id: "parent_message_id" in m ? m.parent_message_id : undefined,
      reply_count: "reply_count" in m ? m.reply_count : undefined,
      created_at: "created_at" in m ? m.created_at : undefined,
    }));
    setChatHistory(mapped);
    setAnswer("");
    setCitations([]);
    setStatusMessage("");
    setAgentMode(null);
    setModeSummary(null);
    setAgentSteps([]);
    setVerification(null);
  }

  const stopGeneration = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    flushTokenBufferSync();
    setLoading(false);
    setStatusMessage("");
  }, [flushTokenBufferSync]);

  async function sendMessage(args: SendMessageArgs) {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    cancelTokenFlush();
    bufferRef.current = "";

    setLoading(true);
    setError("");
    setAnswer("");
    setCitations([]);
    setConfidence(null);
    setAgentMode(null);
    setModeSummary(null);
    setAgentSteps([]);
    setVerification(null);
    setStatusMessage("");

    if (args.historyOverride) {
      setChatHistory(args.historyOverride);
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
    let streamConfidence: number | null = null;
    let streamAgentMode: AgentMode | null = null;
    let streamModeSummary: Record<string, unknown> | null = null;
    let streamVerification: Verification | null = null;
    let streamAgentSteps: AgentStep[] = [];
    let streamError: string | null = null;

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
            chatHistory,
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

      await readChatSseStream(
        response,
        {
          onToken: (text) => {
            fullAnswer += text;
            bufferRef.current += text;
            scheduleTokenFlush();
          },
          onCitation: (citation) => {
            streamCitations = [...streamCitations, citation];
            setCitations(streamCitations);
          },
          onDone: (payload) => {
            if (payload.confidence != null) {
              streamConfidence = payload.confidence;
              setConfidence(payload.confidence);
            }
            if (payload.agent_mode) {
              streamAgentMode = payload.agent_mode;
              setAgentMode(payload.agent_mode);
            }
            if (payload.mode_summary) {
              streamModeSummary = payload.mode_summary;
              setModeSummary(payload.mode_summary);
            }
            if (payload.verification) {
              streamVerification = payload.verification;
              setVerification(payload.verification);
            }
            if (payload.agent_steps) {
              streamAgentSteps = payload.agent_steps;
              setAgentSteps(payload.agent_steps);
            }
            setStatusMessage("");
          },
          onAgentStep: (payload) => {
            streamAgentSteps = [...streamAgentSteps, payload];
            setAgentSteps(streamAgentSteps);
          },
          onStatus: (payload) => {
            setStatusMessage(payload.message ?? payload.stage);
          },
          onError: (payload) => {
            streamError = payload.message || payload.code;
            setError(streamError);
            setStatusMessage("");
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

      if (fullAnswer) {
        const normalizedAnswer = normalizeAssistantAnswer(fullAnswer).trim();
        const assistantMessage: ChatMessage = {
          role: "assistant",
          content: normalizedAnswer,
          citations: streamCitations.length > 0 ? streamCitations : undefined,
          confidence: streamConfidence,
          agent_mode: streamAgentMode,
          mode_summary: streamModeSummary,
          agent_steps: streamAgentSteps.length > 0 ? streamAgentSteps : undefined,
          verification: streamVerification,
        };
        setChatHistory((prev) => {
          const last = prev[prev.length - 1];
          if (last?.role === "assistant" && last.content === assistantMessage.content) {
            return prev;
          }
          if (skipUserInHistory) {
            return [...prev, assistantMessage];
          }
          return [...prev, userMessage, assistantMessage];
        });
        setAnswer("");
        setCitations([]);
      } else if (!skipUserInHistory) {
        setChatHistory((prev) => [...prev, userMessage]);
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setError(err instanceof Error ? err.message : "Unexpected error");
    } finally {
      flushTokenBufferSync();
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
      setLoading(false);
      setStatusMessage("");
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
