import { create } from "zustand";

import { normalizeAssistantAnswer } from "@/lib/assistant-answer";
import type {
  AgentMode,
  AgentStep,
  ChatAttachment,
  ChatMessageWithThread,
  Citation,
  DonePayload,
  MessageStatus,
  Verification,
} from "@/types";

export type StreamScope = "main" | "thread";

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
  context_graph_used?: boolean;
  context_graph_result_count?: number;
  context_graph_root_causes?: string[];
  context_graph_actions?: string[];
  parent_message_id?: number | null;
  reply_count?: number;
  created_at?: string;
  answer_revised?: boolean;
  status?: MessageStatus;
  run_id?: string | null;
  /** Client-only: whether the error that ended this turn can be retried. */
  retryable?: boolean;
};

export type ChatStreamState = {
  answer: string;
  citations: Citation[];
  loading: boolean;
  error: string;
  statusMessage: string;
  chatHistory: ChatMessage[];
  confidence: number | null;
  agentMode: AgentMode | null;
  modeSummary: Record<string, unknown> | null;
  agentSteps: AgentStep[];
  verification: Verification | null;
  contextGraphUsed: boolean;
  contextGraphResultCount: number;
  contextGraphDegraded: boolean;
  contextGraphRootCauses: string[];
  contextGraphActions: string[];
  contextGraphVerification: string | null;
};

type ChatStreamActions = {
  setAnswer: (answer: string) => void;
  appendAnswer: (text: string) => void;
  setCitations: (citations: Citation[]) => void;
  setLoading: (loading: boolean) => void;
  setError: (error: string) => void;
  setStatusMessage: (statusMessage: string) => void;
  setChatHistory: (chatHistory: ChatMessage[]) => void;
  loadHistory: (messages: ChatMessage[] | ChatMessageWithThread[]) => void;
  clearStream: () => void;
  appendHistoryMessages: (messages: ChatMessage[]) => void;
  applyDoneMetadata: (payload: DonePayload) => void;
  resetStreamFields: () => void;
};

export type ChatStreamStore = ChatStreamState & ChatStreamActions;

const initialStreamFields: ChatStreamState = {
  answer: "",
  citations: [],
  loading: false,
  error: "",
  statusMessage: "",
  chatHistory: [],
  confidence: null,
  agentMode: null,
  modeSummary: null,
  agentSteps: [],
  verification: null,
  contextGraphUsed: false,
  contextGraphResultCount: 0,
  contextGraphDegraded: false,
  contextGraphRootCauses: [],
  contextGraphActions: [],
  contextGraphVerification: null,
};

function normalizeHistory(messages: ChatMessage[] | ChatMessageWithThread[]): ChatMessage[] {
  return messages.map((message) => ({
    id: message.id,
    role: message.role,
    content: normalizeAssistantAnswer(message.content),
    attachments: message.attachments,
    citations: message.citations?.length ? message.citations : undefined,
    confidence: message.confidence,
    agent_mode: message.agent_mode,
    mode_summary: message.mode_summary,
    agent_steps: message.agent_steps,
    verification: message.verification,
    context_graph_used: message.context_graph_used,
    context_graph_result_count: message.context_graph_result_count,
    context_graph_root_causes: message.context_graph_root_causes,
    context_graph_actions: message.context_graph_actions,
    parent_message_id: message.parent_message_id,
    reply_count: message.reply_count,
    created_at: message.created_at,
    answer_revised: message.answer_revised,
    status: message.status,
    run_id: message.run_id,
    retryable: message.retryable,
  }));
}

export function createChatStreamStore(_scope: StreamScope = "main") {
  return create<ChatStreamStore>()((set) => ({
    ...initialStreamFields,
    setAnswer: (answer) => set({ answer }),
    appendAnswer: (text) => set((state) => ({ answer: state.answer + text })),
    setCitations: (citations) => set({ citations }),
    setLoading: (loading) => set({ loading }),
    setError: (error) => set({ error }),
    setStatusMessage: (statusMessage) => set({ statusMessage }),
    setChatHistory: (chatHistory) => set({ chatHistory }),
    loadHistory: (messages) => set({ ...initialStreamFields, chatHistory: normalizeHistory(messages) }),
    clearStream: () => set(initialStreamFields),
    appendHistoryMessages: (messages) =>
      set((state) => ({ chatHistory: [...state.chatHistory, ...normalizeHistory(messages)] })),
    applyDoneMetadata: (payload) =>
      set((state) => ({
        confidence: payload.confidence ?? state.confidence,
        agentMode: payload.agent_mode ?? state.agentMode,
        modeSummary: payload.mode_summary ?? state.modeSummary,
        agentSteps: payload.agent_steps ?? state.agentSteps,
        verification: payload.verification ?? state.verification,
        contextGraphUsed: payload.context_graph_used ?? state.contextGraphUsed,
        contextGraphResultCount: payload.context_graph_result_count ?? state.contextGraphResultCount,
        contextGraphDegraded: payload.context_graph_degraded ?? state.contextGraphDegraded,
        contextGraphRootCauses: payload.context_graph_root_causes ?? state.contextGraphRootCauses,
        contextGraphActions: payload.context_graph_actions ?? state.contextGraphActions,
        contextGraphVerification: payload.context_graph_verification ?? state.contextGraphVerification,
        statusMessage: "",
      })),
    resetStreamFields: () =>
      set({
        answer: "",
        citations: [],
        loading: false,
        error: "",
        statusMessage: "",
        confidence: null,
        agentMode: null,
        modeSummary: null,
        agentSteps: [],
        verification: null,
        contextGraphUsed: false,
        contextGraphResultCount: 0,
        contextGraphDegraded: false,
        contextGraphRootCauses: [],
        contextGraphActions: [],
        contextGraphVerification: null,
      }),
  }));
}

export const mainChatStreamStore = createChatStreamStore("main");
export const threadChatStreamStore = createChatStreamStore("thread");
