"use client";

import { useEffect, useState } from "react";
import { MessageSquare, Trash2, Pencil, Check, X, CheckCircle2, Brain } from "lucide-react";
import { useRouter } from "next/navigation";

import { useChatSessionStore } from "@/hooks/use-chat-session-store";
import { useTenantContext } from "@/hooks/use-tenant-context";

export function ChatHistory() {
  const router = useRouter();
  const { tenantId, projectId, scopeMode, hydrated } = useTenantContext();
  const {
    sessions,
    currentSession,
    loading,
    fetchSessions,
    selectSession,
    renameSession,
    removeSession,
  } = useChatSessionStore();

  const [editingId, setEditingId] = useState<number | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const isGeneric = scopeMode === "all_authorized";

  useEffect(() => {
    if (!hydrated) return;
    if (isGeneric) {
      fetchSessions(null, null, "all_authorized");
      return;
    }
    if (tenantId) {
      fetchSessions(tenantId, projectId, "scoped");
    }
  }, [tenantId, projectId, scopeMode, isGeneric, hydrated, fetchSessions]);

  const handleRename = async (sessionId: number) => {
    if (editTitle.trim()) {
      await renameSession(sessionId, editTitle.trim());
    }
    setEditingId(null);
    setEditTitle("");
  };

  const startEditing = (sessionId: number, currentTitle: string) => {
    setEditingId(sessionId);
    setEditTitle(currentTitle);
  };

  const cancelEditing = () => {
    setEditingId(null);
    setEditTitle("");
  };

  const handleSelectSession = async (sessionId: number) => {
    await selectSession(sessionId);
    router.push("/dashboard");
  };

  if (!hydrated) {
    return (
      <div className="p-2">
        <div className="mb-2 px-2 text-xs font-semibold uppercase text-sidebar-text-muted">
          Your chats
        </div>
        <div className="px-2 text-xs text-sidebar-text-muted">Loading...</div>
      </div>
    );
  }

  if (!isGeneric && !tenantId) {
    return (
      <div className="p-2">
        <div className="mb-2 px-2 text-xs font-semibold uppercase text-sidebar-text-muted">
          Your chats
        </div>
        <p className="px-2 text-xs text-sidebar-text-muted">Select a tenant to see chats</p>
      </div>
    );
  }

  if (loading && sessions.length === 0) {
    return (
      <div className="p-2">
        <div className="mb-2 px-2 text-xs font-semibold uppercase text-sidebar-text-muted">
          Your chats
        </div>
        <div className="px-2 text-xs text-sidebar-text-muted">Loading...</div>
      </div>
    );
  }

  return (
    <div className="p-2">
      <div className="mb-2 px-2 text-xs font-semibold uppercase text-sidebar-text-muted">
        Your chats
      </div>
      {sessions.length === 0 ? (
        <p className="px-2 text-xs text-sidebar-text-muted">No chat history yet</p>
      ) : (
        <div className="space-y-1">
          {sessions.map((session) => (
            <div
              key={session.id}
              className={`group flex items-center gap-1 rounded-md px-2 py-2 text-sm transition-colors ${
                currentSession?.id === session.id
                  ? "bg-sidebar-hover text-sidebar-text"
                  : "text-sidebar-text-muted hover:bg-sidebar-hover hover:text-sidebar-text"
              }`}
            >
              {editingId === session.id ? (
                <div className="flex flex-1 items-center gap-1">
                  <input
                    type="text"
                    value={editTitle}
                    onChange={(e) => setEditTitle(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") handleRename(session.id);
                      if (e.key === "Escape") cancelEditing();
                    }}
                    className="flex-1 bg-transparent text-sm outline-none border-b border-sidebar-text-muted"
                    placeholder="Chat title"
                    aria-label="Chat title"
                    autoFocus
                  />
                  <button
                    onClick={() => handleRename(session.id)}
                    className="p-1 hover:text-green-400"
                    title="Save"
                    aria-label="Save"
                  >
                    <Check size={14} />
                  </button>
                  <button
                    onClick={cancelEditing}
                    className="p-1 hover:text-red-400"
                    title="Cancel"
                    aria-label="Cancel"
                  >
                    <X size={14} />
                  </button>
                </div>
              ) : (
                <>
                  <button
                    onClick={() => handleSelectSession(session.id)}
                    className="flex flex-1 items-center gap-2 overflow-hidden"
                  >
                    <MessageSquare size={16} className="shrink-0" />
                    {session.in_memory ? (
                      <Brain size={14} className="shrink-0 text-blue-400" />
                    ) : session.is_resolved ? (
                      <CheckCircle2 size={14} className="shrink-0 text-emerald-400" />
                    ) : null}
                    <span className="truncate">
                      {session.scope_mode === "all_authorized" ? `[All] ${session.title}` : session.title}
                    </span>
                  </button>
                  <div className="hidden group-hover:flex items-center gap-1">
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        startEditing(session.id, session.title);
                      }}
                      className="p-1 hover:text-blue-400"
                      title="Rename"
                    >
                      <Pencil size={14} />
                    </button>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        if (confirm("Delete this chat?")) {
                          removeSession(session.id);
                        }
                      }}
                      className="p-1 hover:text-red-400"
                      title="Delete"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
