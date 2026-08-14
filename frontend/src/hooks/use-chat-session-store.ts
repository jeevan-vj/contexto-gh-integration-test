"use client";

import { create } from "zustand";

import type { ChatSession, ChatSessionDetail } from "@/lib/api-client";
import {
  createChatSession,
  deleteChatSession,
  getChatSession,
  listChatSessions,
  resolveSession as resolveChatSessionApi,
  updateChatSession,
} from "@/lib/api-client";

export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
};

type ChatSessionState = {
  sessions: ChatSession[];
  currentSession: ChatSessionDetail | null;
  loading: boolean;
  error: string;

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
  refreshCurrentSession: () => Promise<void>;
};

export const useChatSessionStore = create<ChatSessionState>((set, get) => ({
  sessions: [],
  currentSession: null,
  loading: false,
  error: "",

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
      set({ currentSession: detail });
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
      set({ currentSession: detail, loading: false });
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
      }));
    } catch (err) {
      set({ error: err instanceof Error ? err.message : "Failed to delete session" });
    }
  },

  clearCurrentSession: () => {
    set({ currentSession: null });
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

  refreshCurrentSession: async () => {
    const { currentSession } = get();
    if (!currentSession) return;
    
    try {
      const detail = await getChatSession(currentSession.id);
      set({ currentSession: detail });
      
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
