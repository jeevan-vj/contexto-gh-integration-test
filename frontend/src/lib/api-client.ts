import { getToken } from "@/lib/auth";
import type { ChatAttachment } from "@/types";

const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const token = typeof window === "undefined" ? "" : getToken();
  const headers: HeadersInit = {
    ...(init?.headers || {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };
  if (!(init?.body instanceof FormData)) {
    (headers as Record<string, string>)["Content-Type"] = "application/json";
  }

  const response = await fetch(`${baseUrl}${path}`, {
    ...init,
    headers,
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `Request failed: ${response.status}`);
  }
  return response.json() as Promise<T>;
}

export async function apiFetchNoContent(path: string, init?: RequestInit): Promise<void> {
  const token = typeof window === "undefined" ? "" : getToken();
  const headers: HeadersInit = {
    ...(init?.headers || {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };
  if (!(init?.body instanceof FormData)) {
    (headers as Record<string, string>)["Content-Type"] = "application/json";
  }

  const response = await fetch(`${baseUrl}${path}`, {
    ...init,
    headers,
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `Request failed: ${response.status}`);
  }
}

export function getApiBaseUrl() {
  return baseUrl;
}

// Chat Session API
export interface ChatSession {
  id: number;
  tenant_id: number;
  project_id: number | null;
  title: string;
  is_resolved: boolean;
  in_memory: boolean;
  created_at: string;
  updated_at: string;
}

export interface ChatMessageDB {
  id: number;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  parent_message_id?: number | null;
  reply_count?: number;
  attachments?: ChatAttachment[];
}

export interface ChatSessionDetail extends ChatSession {
  messages: ChatMessageDB[];
}

export async function createChatSession(
  tenantId: number,
  projectId?: number | null,
  title?: string
): Promise<ChatSession> {
  return apiFetch<ChatSession>("/api/sessions", {
    method: "POST",
    body: JSON.stringify({
      tenant_id: tenantId,
      project_id: projectId ?? null,
      title: title ?? "New Chat",
    }),
  });
}

export async function listChatSessions(
  tenantId: number,
  projectId?: number | null
): Promise<ChatSession[]> {
  const params = new URLSearchParams({ tenant_id: String(tenantId) });
  if (projectId != null) {
    params.set("project_id", String(projectId));
  }
  return apiFetch<ChatSession[]>(`/api/sessions?${params.toString()}`);
}

export async function getChatSession(sessionId: number): Promise<ChatSessionDetail> {
  return apiFetch<ChatSessionDetail>(`/api/sessions/${sessionId}`);
}

export async function updateChatSession(
  sessionId: number,
  payload: { title?: string; is_resolved?: boolean }
): Promise<ChatSession> {
  return apiFetch<ChatSession>(`/api/sessions/${sessionId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function resolveSession(sessionId: number): Promise<ChatSession> {
  return updateChatSession(sessionId, { is_resolved: true });
}

export async function deleteChatSession(sessionId: number): Promise<void> {
  return apiFetchNoContent(`/api/sessions/${sessionId}`, {
    method: "DELETE",
  });
}

export async function uploadChatAttachment(
  file: File,
  tenantId: number
): Promise<ChatAttachment> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("tenant_id", String(tenantId));

  return apiFetch<ChatAttachment>("/api/chat/upload", {
    method: "POST",
    body: formData,
  });
}
