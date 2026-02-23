"use client";

import { create } from "zustand";
import { getApiBaseUrl } from "@/lib/api-client";
import { getToken } from "@/lib/auth";
import type { ChatMessageWithThread } from "@/types";

interface ThreadStoreState {
  isOpen: boolean;
  parentMessage: ChatMessageWithThread | null;
  replies: ChatMessageWithThread[];
  loading: boolean;
  error: string;
  initialInputText: string;

  openThread: (message: ChatMessageWithThread, sessionId: number, initialText?: string) => Promise<void>;
  closeThread: () => void;
  addReply: (reply: ChatMessageWithThread) => void;
  refreshReplies: (sessionId: number, messageId: number) => Promise<void>;
  setInitialInputText: (text: string) => void;
}

export const useThreadStore = create<ThreadStoreState>((set, get) => ({
  isOpen: false,
  parentMessage: null,
  replies: [],
  loading: false,
  error: "",
  initialInputText: "",

  openThread: async (message: ChatMessageWithThread, sessionId: number, initialText?: string) => {
    set({ 
      isOpen: true, 
      parentMessage: message, 
      loading: true, 
      error: "",
      initialInputText: initialText ? `> ${initialText}\n\n` : ""
    });
    try {
      const token = getToken();
      const response = await fetch(`${getApiBaseUrl()}/api/sessions/${sessionId}/messages/${message.id}/thread`, {
        headers: {
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
      });

      if (!response.ok) {
        throw new Error("Failed to load thread replies");
      }

      const data = await response.json();
      set({ replies: data.replies, loading: false });
    } catch (err) {
      set({ error: err instanceof Error ? err.message : "Failed to load thread", loading: false });
    }
  },

  closeThread: () => {
    set({ isOpen: false, parentMessage: null, replies: [], initialInputText: "" });
  },

  addReply: (reply: ChatMessageWithThread) => {
    set((state) => ({
      replies: [...state.replies, reply],
    }));
  },

  refreshReplies: async (sessionId: number, messageId: number) => {
    try {
      const token = getToken();
      const response = await fetch(`${getApiBaseUrl()}/api/sessions/${sessionId}/messages/${messageId}/thread`, {
        headers: {
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
      });

      if (response.ok) {
        const data = await response.json();
        set({ replies: data.replies });
      }
    } catch (err) {
      console.error("Failed to refresh thread replies", err);
    }
  },

  setInitialInputText: (text: string) => {
    set({ initialInputText: text });
  }
}));
