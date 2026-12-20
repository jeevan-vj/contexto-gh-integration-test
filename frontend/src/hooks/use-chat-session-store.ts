"use client";

import { create } from "zustand";

import type { ChatSession, ChatSessionDetail } from "@/lib/api-client";
import {
  createChatSession,
  deleteChatSession,
  getChatSession,
  listSessionMessages,
  listChatSessions,
  resolveSession as resolveChatSessionApi,
  updateChatSession,
} from "@/lib/api-client";
import type { ChatMessageWithThread, DonePayload } from "@/types";

export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
};

type ChatSessionState = {
  sessions: ChatSession[];
  currentSession: ChatSessionDetail | null;
  hasMore: boolean;
  nextBeforeId: number | null;
  loading: boolean;
  error: string;
  /**
   * Bumped when the transcript must be re-read from `currentSession.messages` (switch, older page,
   * refresh). Not bumped by `applyDoneSessionUpdate`, so a finished answer keeps its optimistic append.
   */
  hydrationVersion: number;

  fetchSessions: (
    tenantId?: number | null,
    projectId?: number | null,
    scopeMode?: "scoped" | "all_authorized"
  ) => Promise<void>;
  createSession: (
    tenantId?: number | null,
    projectId?: number | null,
    scopeMode?: "scoped" | "all_authorized"
  ) => Promise<ChatSession>;
  selectSession: (sessionId: number) => Promise<void>;
  renameSession: (sessionId: number, title: string) => Promise<void>;
  resolveSession: (sessionId: number) => Promise<void>;
  removeSession: (sessionId: number) => Promise<void>;
  clearCurrentSession: () => void;
  addMessageToCurrentSession: (message: ChatMessage) => void;
  applyDoneSessionUpdate: (done: DonePayload, messages: ChatMessageWithThread[]) => void;
  loadLatestMessages: (sessionId: number, limit?: number) => Promise<void>;
  loadOlderMessages: () => Promise<void>;
  refreshCurrentSession: () => Promise<void>;
};

export const useChatSessionStore = create<ChatSessionState>((set, get) => ({
  sessions: [],
  currentSession: null,
  hasMore: false,
  nextBeforeId: null,
  loading: false,
  error: "",
  hydrationVersion: 0,

  fetchSessions: async (tenantId, projectId, scopeMode = "scoped") => {
    set({ loading: true, error: "" });
    try {
      const data = await listChatSessions(tenantId, projectId, scopeMode);
      set({ sessions: data, loading: false });
    } catch (err) {
      set({ error: err instanceof Error ? err.message : "Failed to fetch sessions", loading: false });
    }
  },

  createSession: async (tenantId, projectId, scopeMode = "scoped") => {
    set({ error: "" });
    try {
      const session = await createChatSession(tenantId, projectId, undefined, scopeMode);
      set((state) => ({ sessions: [session, ...state.sessions] }));
      // Auto-select the new session
      const detail = await getChatSession(session.id);
      set({ currentSession: detail, hasMore: false, nextBeforeId: null, hydrationVersion: get().hydrationVersion + 1 });
      return session;
    } catch (err) {
      set({ error: err instanceof Error ? err.message : "Failed to create session" });
      throw err;
    }
  },

  selectSession: async (sessionId) => {
    set({ loading: true, error: "" });
    try {
      const detail = await getChatSession(sessionId);
      try {
        const page = await listSessionMessages(sessionId, { limit: 50 });
        set({
          currentSession: { ...detail, messages: page.messages },
          hasMore: page.has_more,
          nextBeforeId: page.next_before_id,
          loading: false,
          hydrationVersion: get().hydrationVersion + 1,
        });
      } catch {
        // Pagination route may be missing on a stale backend; detail still has main-thread messages.
        set({
          currentSession: detail,
          hasMore: false,
          nextBeforeId: null,
          loading: false,
          hydrationVersion: get().hydrationVersion + 1,
        });
      }
    } catch (err) {
      set({ error: err instanceof Error ? err.message : "Failed to load session", loading: false });
    }
  },

  renameSession: async (sessionId, title) => {
    set({ error: "" });
    try {
      const updated = await updateChatSession(sessionId, { title });
      set((state) => ({
        sessions: state.sessions.map((s) =>
          s.id === sessionId ? { ...s, ...updated } : s
        ),
        currentSession:
          state.currentSession?.id === sessionId
            ? { ...state.currentSession, ...updated }
            : state.currentSession,
      }));
    } catch (err) {
      set({ error: err instanceof Error ? err.message : "Failed to rename session" });
    }
  },

  resolveSession: async (sessionId) => {
    set({ error: "" });
    try {
      const updated = await resolveChatSessionApi(sessionId);
      set((state) => ({
        sessions: state.sessions.map((s) =>
          s.id === sessionId ? { ...s, ...updated } : s
        ),
        currentSession:
          state.currentSession?.id === sessionId
            ? { ...state.currentSession, ...updated }
            : state.currentSession,
      }));
    } catch (err) {
      set({ error: err instanceof Error ? err.message : "Failed to resolve session" });
      throw err;
    }
  },

  removeSession: async (sessionId) => {
    set({ error: "" });
    try {
      await deleteChatSession(sessionId);
      set((state) => ({
        sessions: state.sessions.filter((s) => s.id !== sessionId),
        currentSession: state.currentSession?.id === sessionId ? null : state.currentSession,
        hydrationVersion:
          state.currentSession?.id === sessionId ? state.hydrationVersion + 1 : state.hydrationVersion,
      }));
    } catch (err) {
      set({ error: err instanceof Error ? err.message : "Failed to delete session" });
    }
  },

  clearCurrentSession: () => {
    set({ currentSession: null, hasMore: false, nextBeforeId: null, hydrationVersion: get().hydrationVersion + 1 });
  },

  addMessageToCurrentSession: (message) => {
    set((state) => {
      if (!state.currentSession) return state;
      return {
        currentSession: {
          ...state.currentSession,
          messages: [
            ...state.currentSession.messages,
            { ...message, id: Date.now(), created_at: new Date().toISOString() },
          ],
        },
      };
    });
  },

  applyDoneSessionUpdate: (done, messages) => {
    const session = done.session;
    if (!session) return;

    set((state) => {
      const currentSession =
        state.currentSession?.id === session.id
          ? {
              ...state.currentSession,
              ...session,
              messages: [
                ...state.currentSession.messages,
                ...messages.filter(
                  (message) =>
                    message.id == null ||
                    !state.currentSession!.messages.some((existing) => existing.id === message.id)
                ),
              ],
            }
          : state.currentSession;
      const matchingSession = state.sessions.find((item) => item.id === session.id);
      const sessionSummary: ChatSession = {
        ...(matchingSession ?? {
          id: session.id,
          tenant_id: currentSession?.tenant_id ?? null,
          project_id: currentSession?.project_id ?? null,
          created_at: currentSession?.created_at ?? session.updated_at,
          in_memory: currentSession?.in_memory ?? false,
        }),
        ...session,
      };

      return {
        currentSession,
        sessions: [
          sessionSummary,
          ...state.sessions.filter((item) => item.id !== session.id),
        ],
      };
    });
  },

  loadLatestMessages: async (sessionId, limit = 50) => {
    const page = await listSessionMessages(sessionId, { limit });
    set((state) => ({
      currentSession:
        state.currentSession?.id === sessionId
          ? { ...state.currentSession, messages: page.messages }
          : state.currentSession,
      hasMore: page.has_more,
      nextBeforeId: page.next_before_id,
      hydrationVersion: state.hydrationVersion + 1,
    }));
  },

  loadOlderMessages: async () => {
    const { currentSession, hasMore, nextBeforeId } = get();
    if (!currentSession || !hasMore || nextBeforeId == null) return;

    const page = await listSessionMessages(currentSession.id, {
      limit: 50,
      beforeId: nextBeforeId,
    });
    set((state) => {
      if (state.currentSession?.id !== currentSession.id) return state;
      const existingIds = new Set(state.currentSession.messages.map((message) => message.id));
      const olderMessages = page.messages.filter((message) => !existingIds.has(message.id));
      return {
        currentSession: {
          ...state.currentSession,
          messages: [...olderMessages, ...state.currentSession.messages],
        },
        hasMore: page.has_more,
        nextBeforeId: page.next_before_id,
        hydrationVersion: state.hydrationVersion + 1,
      };
    });
  },

  refreshCurrentSession: async () => {
    const { currentSession } = get();
    if (!currentSession) return;
    
    try {
      const detail = await getChatSession(currentSession.id);
      set({ currentSession: detail, hydrationVersion: get().hydrationVersion + 1 });
      
      // Also update the session in the list (for updated_at and title)
      set((state) => ({
        sessions: state.sessions.map((s) =>
          s.id === detail.id ? { ...s, ...detail } : s
        ),
      }));
    } catch (err) {
      console.error("Failed to refresh session:", err);
    }
  },
}));
