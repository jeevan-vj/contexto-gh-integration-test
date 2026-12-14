"use client";

import dynamic from "next/dynamic";
import { FormEvent, useState, useRef, useEffect, useCallback } from "react";
import { MessageSquare, FileText, CheckCircle2, Brain } from "lucide-react";

import { AgentModePicker } from "@/components/chat/agent-mode-picker";
import { ChatTranscript } from "@/components/chat/chat-transcript";
import { LiveAssistantBubble } from "@/components/chat/live-assistant-bubble";
import { MessageBubble } from "@/components/chat/message-bubble";
import { ChatInput, type ChatSubmitOptions } from "@/components/chat/chat-input";
import { ModelPicker } from "@/components/chat/model-picker";
import { useChatStream, type ChatMessage } from "@/hooks/use-chat-stream";
import { usePinnedScroll } from "@/hooks/use-pinned-scroll";
import { useTenantContext } from "@/hooks/use-tenant-context";
import { useChatSessionStore } from "@/hooks/use-chat-session-store";
import { useThreadStore } from "@/hooks/use-thread-store";
import { useModelContext } from "@/hooks/use-model-context";
import { useAgentModeContext } from "@/hooks/use-agent-mode-context";
import {
  approveSessionResolution,
  draftSessionResolution,
  uploadChatAttachment,
  type SessionResolutionDraft,
} from "@/lib/api-client";
import { sessionMatchesScope } from "@/lib/session-scope";
import { useDashboardBootstrapContext } from "@/providers/dashboard-bootstrap-provider";
import type { ChatAttachment, ChatMessageWithThread } from "@/types";

const ThreadPanel = dynamic(
  () => import("./thread-panel").then((module) => ({ default: module.ThreadPanel })),
  { ssr: false }
);
const ResolutionDraftModal = dynamic(
  () => import("./resolution-draft-modal").then((module) => ({ default: module.ResolutionDraftModal })),
  { ssr: false }
);

interface AttachedFile {
  file: File;
  previewUrl?: string;
}

const MAX_ATTACHMENTS = 5;

export function ChatInterface() {
  const { tenantId, projectId, scopeMode } = useTenantContext();
  const [message, setMessage] = useState("");
  const [pendingUserMessage, setPendingUserMessage] = useState<string | null>(null);
  const [pendingAttachments, setPendingAttachments] = useState<ChatAttachment[]>([]);
  const [resolving, setResolving] = useState(false);
  const [draft, setDraft] = useState<SessionResolutionDraft | null>(null);
  const [draftError, setDraftError] = useState("");
  const [attachedFiles, setAttachedFiles] = useState<AttachedFile[]>([]);
  const [uploading, setUploading] = useState(false);
  const [editingMessageId, setEditingMessageId] = useState<number | null>(null);
  const [editDraft, setEditDraft] = useState("");
  const {
    loading,
    error,
    chatHistory,
    sendMessage,
    stopGeneration,
    clearHistory,
    loadHistory,
  } = useChatStream({ reactive: "shell" });
  const {
    currentSession,
    createSession,
    clearCurrentSession,
    refreshCurrentSession,
    hasMore,
    loadOlderMessages,
  } = useChatSessionStore();
  const { isOpen: isThreadOpen, openThread, closeThread } = useThreadStore();
  const { selectedModelId, setAvailableModels } = useModelContext();
  const { models } = useDashboardBootstrapContext();
  const { selectedAgentMode } = useAgentModeContext();
  const { containerRef, sentinelRef, onScroll, scheduleScrollToBottom, setStreaming } = usePinnedScroll();
  const sendingRef = useRef(false);

  useEffect(() => {
    setAvailableModels(models);
  }, [models, setAvailableModels]);

  useEffect(() => {
    if (currentSession) {
      const messages: ChatMessageWithThread[] = currentSession.messages.map((m) => ({
        id: m.id,
        role: m.role,
        content: m.content,
        created_at: m.created_at,
        parent_message_id: m.parent_message_id ?? null,
        reply_count: m.reply_count ?? 0,
        attachments: m.attachments,
        citations: m.citations,
        confidence: m.confidence,
        agent_mode: m.agent_mode,
        mode_summary: m.mode_summary,
        agent_steps: m.agent_steps,
        verification: m.verification,
      }));
      loadHistory(messages);
    } else {
      clearHistory();
    }
    // Include messages so pagination / detail fallback still hydrates the transcript.
  }, [currentSession?.id, currentSession?.messages]);

  useEffect(() => {
    closeThread();
  }, [currentSession?.id]);

  useEffect(() => {
    if (currentSession && !sessionMatchesScope(currentSession, { scopeMode, tenantId, projectId })) {
      clearCurrentSession();
    }
  }, [currentSession, scopeMode, tenantId, projectId, clearCurrentSession]);

  useEffect(() => {
    setStreaming(loading);
  }, [loading, setStreaming]);

  useEffect(() => {
    scheduleScrollToBottom();
  }, [chatHistory.length, scheduleScrollToBottom]);

  const handleFilesAdded = useCallback(
    (files: File[]) => {
      const remaining = MAX_ATTACHMENTS - attachedFiles.length;
      const toAdd = files.slice(0, remaining);

      const newAttached: AttachedFile[] = toAdd.map((file) => {
        const previewUrl = file.type.startsWith("image/")
          ? URL.createObjectURL(file)
          : undefined;
        return { file, previewUrl };
      });

      setAttachedFiles((prev) => [...prev, ...newAttached]);
    },
    [attachedFiles.length]
  );

  const handleRemoveFile = useCallback((index: number) => {
    setAttachedFiles((prev) => {
      const removed = prev[index];
      if (removed?.previewUrl) URL.revokeObjectURL(removed.previewUrl);
      return prev.filter((_, i) => i !== index);
    });
  }, []);

  async function onSubmit(e: FormEvent, options: ChatSubmitOptions) {
    e.preventDefault();
    const webSearch = options.webSearch;
    const hasText = message.trim().length > 0;
    const hasFiles = attachedFiles.length > 0;
    const isGeneric = scopeMode === "all_authorized";
    if ((!hasText && !hasFiles) || (!isGeneric && !tenantId)) return;
    if (isGeneric && hasFiles) return;
    if (sendingRef.current) return;
    sendingRef.current = true;

    const userMessage = message;
    const filesToUpload = isGeneric ? [] : [...attachedFiles];
    setPendingUserMessage(userMessage || (hasFiles ? `[${filesToUpload.length} file(s) attached]` : ""));
    setMessage("");
    setAttachedFiles([]);

    // Upload files
    let uploadedAttachments: ChatAttachment[] = [];
    if (filesToUpload.length > 0 && tenantId) {
      setUploading(true);
      try {
        const results = await Promise.all(
          filesToUpload.map((af) => uploadChatAttachment(af.file, tenantId))
        );
        uploadedAttachments = results;
        setPendingAttachments(results);
      } catch (err) {
        console.error("File upload failed:", err);
      } finally {
        setUploading(false);
      }
      // Revoke preview URLs
      filesToUpload.forEach((af) => {
        if (af.previewUrl) URL.revokeObjectURL(af.previewUrl);
      });
    }

    // Auto-create session if none exists
    let sessionId = currentSession?.id ?? null;
    if (!sessionId) {
      try {
        const newSession = isGeneric
          ? await createSession(null, null, "all_authorized")
          : tenantId
            ? await createSession(tenantId, projectId, "scoped")
            : null;
        sessionId = newSession?.id ?? null;
      } catch {
        // Continue without session
      }
    }

    try {
      await sendMessage({
        message: userMessage || "Please analyze the attached file(s).",
        scopeMode,
        tenantId: isGeneric ? null : tenantId,
        projectId: isGeneric ? null : projectId,
        sessionId,
        attachments: uploadedAttachments,
        modelId: selectedModelId,
        agentMode: selectedAgentMode,
        webSearch,
      });
      setPendingUserMessage(null);
      setPendingAttachments([]);

    } finally {
      sendingRef.current = false;
    }
  }

  const handleReplyClick = useCallback(
    (msg: ChatMessageWithThread, selectedText?: string) => {
      if (currentSession?.id && msg.id) {
        openThread(msg, currentSession.id, selectedText);
      }
    },
    [currentSession?.id, openThread]
  );

  const handleRegenerate = useCallback(
    async (msg: ChatMessageWithThread) => {
      const isGeneric = scopeMode === "all_authorized";
      if ((!isGeneric && !tenantId) || loading) return;
      const idx = chatHistory.findIndex((m) => m.id === msg.id);
      if (idx <= 0) return;
      const userMsg = chatHistory[idx - 1];
      if (userMsg.role !== "user") return;

      const historyOverride = chatHistory.slice(0, idx - 1) as ChatMessageWithThread[];
      loadHistory(historyOverride);
      setPendingUserMessage(userMsg.content);

      const sessionId = currentSession?.id ?? null;
      try {
        await sendMessage({
          message: userMsg.content,
          scopeMode,
          tenantId: isGeneric ? null : tenantId,
          projectId: isGeneric ? null : projectId,
          sessionId,
          modelId: selectedModelId,
          agentMode: selectedAgentMode,
          historyOverride,
          regenerateAssistantMessageId:
            sessionId && msg.id && msg.id > 0 ? msg.id : null,
        });
        setPendingUserMessage(null);
      } catch {
        /* error surfaced by hook */
      }
    },
    [
      chatHistory,
      currentSession?.id,
      loadHistory,
      loading,
      projectId,
      scopeMode,
      selectedAgentMode,
      selectedModelId,
      sendMessage,
      tenantId,
    ]
  );

  const handleEditStart = useCallback((msg: ChatMessageWithThread) => {
    if (!msg.id || msg.id < 0) return;
    setEditingMessageId(msg.id);
    setEditDraft(msg.content);
  }, []);

  const handleEditCancel = useCallback(() => {
    setEditingMessageId(null);
    setEditDraft("");
  }, []);

  const handleEditSubmit = useCallback(async () => {
    const isGeneric = scopeMode === "all_authorized";
    if ((!isGeneric && !tenantId) || editingMessageId == null || !editDraft.trim() || loading) return;
    const idx = chatHistory.findIndex((m) => m.id === editingMessageId);
    if (idx < 0) return;
    const historyOverride = chatHistory.slice(0, idx) as ChatMessageWithThread[];
    loadHistory(historyOverride);
    setEditingMessageId(null);
    setPendingUserMessage(editDraft.trim());

    const sessionId = currentSession?.id ?? null;
    try {
      await sendMessage({
        message: editDraft.trim(),
        scopeMode,
        tenantId: isGeneric ? null : tenantId,
        projectId: isGeneric ? null : projectId,
        sessionId,
        modelId: selectedModelId,
        agentMode: selectedAgentMode,
        historyOverride,
        editUserMessageId:
          sessionId && editingMessageId > 0 ? editingMessageId : null,
      });
      setPendingUserMessage(null);
      setEditDraft("");
    } catch {
      /* error surfaced by hook */
    }
  }, [
    chatHistory,
    currentSession?.id,
    editDraft,
    editingMessageId,
    loadHistory,
    loading,
    projectId,
    scopeMode,
    selectedAgentMode,
    selectedModelId,
    sendMessage,
    tenantId,
  ]);

  const handleLoadOlder = useCallback(async () => {
    await loadOlderMessages();
    const session = useChatSessionStore.getState().currentSession;
    if (!session) return;
    loadHistory(
      session.messages.map((m) => ({
        id: m.id,
        role: m.role,
        content: m.content,
        created_at: m.created_at,
        parent_message_id: m.parent_message_id ?? null,
        reply_count: m.reply_count ?? 0,
        attachments: m.attachments,
        citations: m.citations,
        confidence: m.confidence,
        agent_mode: m.agent_mode,
        mode_summary: m.mode_summary,
        agent_steps: m.agent_steps,
        verification: m.verification,
      }))
    );
  }, [loadHistory, loadOlderMessages]);

  const isEmpty = chatHistory.length === 0 && !pendingUserMessage;
  const isGeneric = scopeMode === "all_authorized";
  const canChat = isGeneric || Boolean(tenantId);

  async function handleResolveSession() {
    if (!currentSession?.id || currentSession.is_resolved) return;
    if (currentSession.scope_mode === "all_authorized" || scopeMode === "all_authorized") return;
    setResolving(true);
    setDraftError("");
    try {
      setDraft(await draftSessionResolution(currentSession.id));
    } catch (err) {
      setDraftError(err instanceof Error ? err.message : "Unable to prepare resolution draft");
    } finally {
      setResolving(false);
    }
  }

  async function handleApproveDraft(next: SessionResolutionDraft) {
    if (!currentSession?.id) return;
    setResolving(true);
    setDraftError("");
    try {
      await approveSessionResolution(currentSession.id, next);
      setDraft(null);
      await refreshCurrentSession();
    } catch (err) {
      setDraftError(err instanceof Error ? err.message : "Unable to approve resolution");
    } finally {
      setResolving(false);
    }
  }

  return (
    <div className="flex h-full relative overflow-hidden">
      {isThreadOpen && (
        <div 
          className="md:hidden fixed inset-0 z-30 bg-black/50 animate-in fade-in duration-200"
          onClick={() => useThreadStore.getState().closeThread()}
        />
      )}
      
      <div className={`flex flex-col relative transition-[width] duration-300 ease-out motion-reduce:transition-none ${isThreadOpen ? 'w-full md:w-[60%]' : 'w-full'}`}>
        {currentSession && (
          <div className="mx-auto mt-4 flex w-full max-w-3xl items-center justify-end gap-2 px-4">
            {!currentSession.is_resolved ? (
              <button
                onClick={handleResolveSession}
                disabled={resolving || loading}
                className="inline-flex items-center gap-2 rounded-full border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 transition-colors hover:bg-emerald-500/20 disabled:cursor-not-allowed disabled:opacity-60"
                title="Mark this chat as resolved and save it to memory"
              >
                <CheckCircle2 size={14} />
                {resolving ? "Preparing..." : "Resolve & Save to Memory"}
              </button>
            ) : (
              <>
                <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300">
                  <CheckCircle2 size={14} />
                  Resolved
                </span>
                {currentSession.in_memory && (
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-blue-500/40 bg-blue-500/10 px-3 py-1.5 text-xs font-medium text-blue-300">
                    <Brain size={14} />
                    In Memory
                  </span>
                )}
              </>
            )}
          </div>
        )}
        <div
          ref={containerRef as React.RefObject<HTMLDivElement>}
          onScroll={onScroll}
          className="flex-1 overflow-y-auto px-4 pb-32 pt-8"
          data-streaming={loading ? "true" : "false"}
        >
          <div className="mx-auto flex max-w-3xl flex-col gap-6">
            {isEmpty ? (
              <div className="flex h-full flex-col items-center justify-center pt-24 text-center">
                <h2 className="mb-8 text-3xl font-semibold text-sidebar-text">What can I help with?</h2>
                
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 max-w-2xl w-full px-4">
                  <button 
                    onClick={() => setMessage("How do I ingest a new document?")}
                    className="flex flex-col items-start gap-1 rounded-xl border border-input-border p-3 text-sm hover:bg-sidebar-hover transition-colors text-left text-sidebar-text"
                  >
                    <FileText className="text-amber-400 mb-1" size={18} />
                    <span className="font-medium">Ingestion guide</span>
                    <span className="text-sidebar-text-muted text-xs">Learn how to upload files</span>
                  </button>
                  <button 
                    onClick={() => setMessage("Summarize the latest project updates")}
                    className="flex flex-col items-start gap-1 rounded-xl border border-input-border p-3 text-sm hover:bg-sidebar-hover transition-colors text-left text-sidebar-text"
                  >
                    <MessageSquare className="text-blue-400 mb-1" size={18} />
                    <span className="font-medium">Summarize updates</span>
                    <span className="text-sidebar-text-muted text-xs">Get a quick overview</span>
                  </button>
                </div>
              </div>
            ) : (
              <>
                <ChatTranscript
                  chatHistory={chatHistory as ChatMessageWithThread[]}
                  onReplyClick={handleReplyClick}
                  onRegenerate={handleRegenerate}
                  onEdit={handleEditStart}
                  editingMessageId={editingMessageId}
                  editDraft={editDraft}
                  onEditDraftChange={setEditDraft}
                  onEditSubmit={handleEditSubmit}
                  onEditCancel={handleEditCancel}
                  hasMore={hasMore}
                  onLoadOlder={handleLoadOlder}
                  scrollContainerRef={containerRef}
                />

                {pendingUserMessage && (
                  <MessageBubble 
                    message={{
                      id: -1,
                      role: "user",
                      content: pendingUserMessage,
                      created_at: "",
                      parent_message_id: null,
                      reply_count: 0,
                      attachments: pendingAttachments.length > 0 ? pendingAttachments : undefined,
                    }}
                  />
                )}

                <LiveAssistantBubble onAnswerChange={scheduleScrollToBottom} />
              </>
            )}
            <div ref={sentinelRef as React.RefObject<HTMLDivElement>} />
          </div>
        </div>

        <div className="absolute bottom-0 left-0 right-0 bg-gradient-to-t from-main-bg via-main-bg to-transparent px-4 pb-6 pt-10">
          <div className="mx-auto max-w-3xl mb-2 flex items-center justify-between gap-2">
            <div className="flex items-center gap-3">
              <ModelPicker />
              <AgentModePicker />
            </div>
            {loading && (
              <button
                type="button"
                onClick={stopGeneration}
                className="rounded-full border border-red-500/40 bg-red-500/10 px-3 py-1 text-xs font-medium text-red-300 hover:bg-red-500/20"
              >
                Stop
              </button>
            )}
          </div>
          <ChatInput 
            message={message}
            setMessage={setMessage}
            onSubmit={onSubmit}
            loading={loading}
            disabled={!canChat}
            agentMode={selectedAgentMode}
            attachedFiles={attachedFiles}
            onFilesAdded={handleFilesAdded}
            onRemoveFile={handleRemoveFile}
            uploading={uploading}
            attachmentsDisabled={isGeneric}
            attachmentsDisabledReason="Attachments are disabled in All authorized workspaces chat"
          />
          {error && (
            <div className="mx-auto max-w-3xl text-center mt-2">
              <p className="text-xs text-red-500">{error}</p>
            </div>
          )}
          <div className="mx-auto max-w-3xl text-center mt-2">
            <p className="text-[11px] text-sidebar-text-muted">
              {isGeneric
                ? "Generic chat searches all workspaces you can access. Attachments are disabled."
                : "Contexto can make mistakes. Consider verifying important information."}
            </p>
          </div>
        </div>
      </div>

      {isThreadOpen && (
        <div className="absolute right-0 z-40 w-full max-w-md h-full md:relative md:w-[40%] md:max-w-none shrink-0 border-l border-sidebar-border shadow-2xl md:shadow-none bg-main-bg animate-in slide-in-from-right-8 md:slide-in-from-right-4 duration-300 ease-out motion-reduce:animate-none">
          <ThreadPanel />
        </div>
      )}
      {draft ? (
        <ResolutionDraftModal
          draft={draft}
          saving={resolving}
          error={draftError}
          onCancel={() => {
            setDraft(null);
            setDraftError("");
          }}
          onApprove={handleApproveDraft}
        />
      ) : null}
    </div>
  );
}
