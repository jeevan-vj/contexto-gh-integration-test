"use client";

import { useState, useCallback } from "react";

import {
  ChatSession,
  ChatSessionDetail,
  createChatSession,
  deleteChatSession,
  getChatSession,
  listChatSessions,
  updateChatSession,
} from "@/lib/api-client";

type UseChatSessionsReturn = {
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
  removeSession: (sessionId: number) => Promise<void>;
  clearCurrentSession: () => void;
};

export function useChatSessions(): UseChatSessionsReturn {
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [currentSession, setCurrentSession] = useState<ChatSessionDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const fetchSessions = useCallback(async (
    tenantId?: number | null,
    projectId?: number | null,
    scopeMode: "scoped" | "all_authorized" = "scoped"
  ) => {
    setLoading(true);
    setError("");
    try {
      const data = await listChatSessions(tenantId, projectId, scopeMode);
      setSessions(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch sessions");
    } finally {
      setLoading(false);
    }
  }, []);

  const createSession = useCallback(async (
    tenantId?: number | null,
    projectId?: number | null,
    scopeMode: "scoped" | "all_authorized" = "scoped"
  ) => {
    setError("");
    try {
      const session = await createChatSession(tenantId, projectId, undefined, scopeMode);
      setSessions((prev) => [session, ...prev]);
      return session;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create session");
      throw err;
    }
  }, []);

  const selectSession = useCallback(async (sessionId: number) => {
    setLoading(true);
    setError("");
    try {
      const detail = await getChatSession(sessionId);
      setCurrentSession(detail);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load session");
    } finally {
      setLoading(false);
    }
  }, []);

  const renameSession = useCallback(async (sessionId: number, title: string) => {
    setError("");
    try {
      const updated = await updateChatSession(sessionId, { title });
      setSessions((prev) =>
        prev.map((s) => (s.id === sessionId ? { ...s, ...updated } : s))
      );
      if (currentSession?.id === sessionId) {
        setCurrentSession((prev) => (prev ? { ...prev, ...updated } : prev));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to rename session");
    }
  }, [currentSession?.id]);

  const removeSession = useCallback(async (sessionId: number) => {
    setError("");
    try {
      await deleteChatSession(sessionId);
      setSessions((prev) => prev.filter((s) => s.id !== sessionId));
      if (currentSession?.id === sessionId) {
        setCurrentSession(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete session");
    }
  }, [currentSession?.id]);

  const clearCurrentSession = useCallback(() => {
    setCurrentSession(null);
  }, []);

  return {
    sessions,
    currentSession,
    loading,
    error,
    fetchSessions,
    createSession,
    selectSession,
    renameSession,
    removeSession,
    clearCurrentSession,
  };
}
