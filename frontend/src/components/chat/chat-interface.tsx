"use client";

import { FormEvent, useState, useRef, useEffect, useCallback } from "react";
import { MessageSquare, FileText, CheckCircle2, Brain } from "lucide-react";

import { CitationCard } from "@/components/chat/citation-card";
import { MessageBubble } from "@/components/chat/message-bubble";
import { StreamingText } from "@/components/chat/streaming-text";
import { ChatInput } from "@/components/chat/chat-input";
import { ThreadPanel } from "@/components/chat/thread-panel";
import { ModelPicker } from "@/components/chat/model-picker";
import { useChatStream, type ChatMessage } from "@/hooks/use-chat-stream";
import { useTenantContext } from "@/hooks/use-tenant-context";
import { useChatSessionStore } from "@/hooks/use-chat-session-store";
import { useThreadStore } from "@/hooks/use-thread-store";
import { useModelContext } from "@/hooks/use-model-context";
import { uploadChatAttachment, fetchLLMModels } from "@/lib/api-client";
import type { ChatAttachment, ChatMessageWithThread } from "@/types";

interface AttachedFile {
  file: File;
  previewUrl?: string;
}

const MAX_ATTACHMENTS = 5;

export function ChatInterface() {
  const { tenantId, projectId } = useTenantContext();
  const [message, setMessage] = useState("");
  const [pendingUserMessage, setPendingUserMessage] = useState<string | null>(null);
  const [pendingAttachments, setPendingAttachments] = useState<ChatAttachment[]>([]);
  const [resolving, setResolving] = useState(false);
  const [attachedFiles, setAttachedFiles] = useState<AttachedFile[]>([]);
  const [uploading, setUploading] = useState(false);
  const { answer, citations, loading, error, chatHistory, confidence, sendMessage, clearHistory, loadHistory } = useChatStream();
  const { currentSession, createSession, resolveSession, refreshCurrentSession } = useChatSessionStore();
  const { isOpen: isThreadOpen, openThread, closeThread } = useThreadStore();
  const { selectedModelId, setAvailableModels } = useModelContext();
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const sendingRef = useRef(false);

  useEffect(() => {
    fetchLLMModels()
      .then(setAvailableModels)
      .catch(() => {});
  }, [setAvailableModels]);

  useEffect(() => {
    if (currentSession) {
      const messages: ChatMessageWithThread[] = currentSession.messages.map((m) => ({
        id: m.id,
        role: m.role,
        content: m.content,
        created_at: m.created_at,
        parent_message_id: m.parent_message_id,
        reply_count: m.reply_count,
        attachments: m.attachments,
      }));
      loadHistory(messages);
    } else {
      clearHistory();
    }
    closeThread();
  }, [currentSession?.id]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chatHistory, answer, citations]);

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

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const hasText = message.trim().length > 0;
    const hasFiles = attachedFiles.length > 0;
    if ((!hasText && !hasFiles) || !tenantId) return;
    if (sendingRef.current) return;
    sendingRef.current = true;

    const userMessage = message;
    const filesToUpload = [...attachedFiles];
    setPendingUserMessage(userMessage || (hasFiles ? `[${filesToUpload.length} file(s) attached]` : ""));
    setMessage("");
    setAttachedFiles([]);

    // Upload files
    let uploadedAttachments: ChatAttachment[] = [];
    if (filesToUpload.length > 0) {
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
    if (!sessionId && tenantId) {
      try {
        const newSession = await createSession(tenantId, projectId);
        sessionId = newSession.id;
      } catch {
        // Continue without session
      }
    }

    try {
      await sendMessage({
        message: userMessage || "Please analyze the attached file(s).",
        tenantId,
        projectId,
        sessionId,
        attachments: uploadedAttachments,
        modelId: selectedModelId,
      });
      setPendingUserMessage(null);
      setPendingAttachments([]);

      if (sessionId) {
        await refreshCurrentSession();
      }
    } finally {
      sendingRef.current = false;
    }
  }

  const handleReplyClick = (msg: ChatMessageWithThread, selectedText?: string) => {
    if (currentSession?.id && msg.id) {
      openThread(msg, currentSession.id, selectedText);
    }
  };

  const isEmpty = chatHistory.length === 0 && !pendingUserMessage;

  async function handleResolveSession() {
    if (!currentSession?.id || currentSession.is_resolved) return;
    setResolving(true);
    try {
      await resolveSession(currentSession.id);
      await refreshCurrentSession();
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
                {resolving ? "Saving..." : "Resolve & Save to Memory"}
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
        <div className="flex-1 overflow-y-auto px-4 pb-32 pt-8 scroll-smooth">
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
                {chatHistory.map((msg, i) => (
                  <div key={msg.id || `msg-${i}`}>
                    <MessageBubble 
                      message={msg as ChatMessageWithThread} 
                      onReplyClick={handleReplyClick} 
                    />
                    {msg.role === "assistant" && msg.citations && msg.citations.length > 0 && (
                      <div className="ml-12 mt-2 mb-4">
                        <div className="mb-2 flex items-center gap-3 text-xs font-semibold uppercase text-sidebar-text-muted">
                          <span>Sources</span>
                          {msg.confidence != null && (
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-medium normal-case ${
                                msg.confidence >= 0.8
                                  ? "bg-green-600/20 text-green-400"
                                  : msg.confidence >= 0.5
                                    ? "bg-yellow-600/20 text-yellow-400"
                                    : "bg-red-600/20 text-red-400"
                              }`}
                            >
                              {Math.round(msg.confidence * 100)}% confidence
                            </span>
                          )}
                        </div>
                        <div className="grid gap-2 sm:grid-cols-2 md:grid-cols-3">
                          {msg.citations.map((citation, idx) => (
                            <CitationCard key={`hist-${i}-${citation.source_name}-${idx}`} citation={citation} />
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                ))}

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

                {(answer || loading) && (
                  <div className="flex w-full gap-4 mb-2">
                    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-sidebar-border bg-main-bg">
                      <span className="text-xs font-bold text-sidebar-text">C</span>
                    </div>
                    <div className="flex-1 space-y-4 overflow-hidden px-1 text-sm text-sidebar-text">
                      {answer ? (
                        <StreamingText text={answer} />
                      ) : (
                        <div className="flex h-6 items-center gap-1">
                          <span className="h-2 w-2 rounded-full bg-sidebar-text-muted animate-bounce" />
                          <span className="h-2 w-2 rounded-full bg-sidebar-text-muted animate-bounce delay-150" />
                          <span className="h-2 w-2 rounded-full bg-sidebar-text-muted animate-bounce delay-300" />
                        </div>
                      )}

                      {citations.length > 0 && (
                        <div className="mt-4">
                          <div className="mb-2 flex items-center gap-3 text-xs font-semibold uppercase text-sidebar-text-muted">
                            <span>Sources</span>
                            {confidence != null && (
                              <span
                                className={`rounded-full px-2 py-0.5 text-[10px] font-medium normal-case ${
                                  confidence >= 0.8
                                    ? "bg-green-600/20 text-green-400"
                                    : confidence >= 0.5
                                      ? "bg-yellow-600/20 text-yellow-400"
                                      : "bg-red-600/20 text-red-400"
                                }`}
                              >
                                {Math.round(confidence * 100)}% confidence
                              </span>
                            )}
                          </div>
                          <div className="grid gap-2 sm:grid-cols-2 md:grid-cols-3">
                            {citations.map((citation, idx) => (
                              <CitationCard key={`${citation.source_name}-${idx}`} citation={citation} />
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </>
            )}
            <div ref={messagesEndRef} />
          </div>
        </div>

        <div className="absolute bottom-0 left-0 right-0 bg-gradient-to-t from-main-bg via-main-bg to-transparent px-4 pb-6 pt-10">
          <div className="mx-auto max-w-3xl mb-2 flex justify-start">
            <ModelPicker />
          </div>
          <ChatInput 
            message={message}
            setMessage={setMessage}
            onSubmit={onSubmit}
            loading={loading}
            disabled={!tenantId}
            attachedFiles={attachedFiles}
            onFilesAdded={handleFilesAdded}
            onRemoveFile={handleRemoveFile}
            uploading={uploading}
          />
          {error && (
            <div className="mx-auto max-w-3xl text-center mt-2">
              <p className="text-xs text-red-500">{error}</p>
            </div>
          )}
          <div className="mx-auto max-w-3xl text-center mt-2">
            <p className="text-[11px] text-sidebar-text-muted">
              Contexto can make mistakes. Consider verifying important information.
            </p>
          </div>
        </div>
      </div>

      {isThreadOpen && (
        <div className="absolute right-0 z-40 w-full max-w-md h-full md:relative md:w-[40%] md:max-w-none shrink-0 border-l border-sidebar-border shadow-2xl md:shadow-none bg-main-bg animate-in slide-in-from-right-8 md:slide-in-from-right-4 duration-300 ease-out motion-reduce:animate-none">
          <ThreadPanel />
        </div>
      )}
    </div>
  );
}
