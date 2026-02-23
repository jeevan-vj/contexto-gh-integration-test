"use client";

import { useState } from "react";

import { getApiBaseUrl } from "@/lib/api-client";
import { getToken } from "@/lib/auth";
import type { Citation, StreamEvent } from "@/types";

type StreamState = {
  answer: string;
  citations: Citation[];
  loading: boolean;
  error: string;
  sendMessage: (args: { message: string; tenantId: number; projectId?: number | null }) => Promise<void>;
};

export function useChatStream(): StreamState {
  const [answer, setAnswer] = useState("");
  const [citations, setCitations] = useState<Citation[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function sendMessage(args: { message: string; tenantId: number; projectId?: number | null }) {
    setLoading(true);
    setError("");
    setAnswer("");
    setCitations([]);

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
        }),
      });

      if (!response.ok || !response.body) {
        setError("Failed to stream response");
        return;
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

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
              setAnswer((prev) => prev + event.payload.text);
            } else if (event.type === "citation") {
              setCitations((prev) => [...prev, event.payload]);
            }
          } catch {
          }
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unexpected error");
    } finally {
      setLoading(false);
    }
  }

  return { answer, citations, loading, error, sendMessage };
}
