import { FormEvent, useState, useRef, useEffect } from "react";
import { X } from "lucide-react";
import { useThreadStore } from "@/hooks/use-thread-store";
import { useTenantContext } from "@/hooks/use-tenant-context";
import { useChatStream } from "@/hooks/use-chat-stream";
import { useChatSessionStore } from "@/hooks/use-chat-session-store";
import { useAgentModeContext } from "@/hooks/use-agent-mode-context";
import { useModelContext } from "@/hooks/use-model-context";
import { MessageBubble } from "@/components/chat/message-bubble";
import { ChatInput, type ChatSubmitOptions } from "@/components/chat/chat-input";
import { StreamingText } from "@/components/chat/streaming-text";
import { CitationCard } from "@/components/chat/citation-card";

export function ThreadPanel() {
  const { tenantId, projectId } = useTenantContext();
  const { parentMessage, replies, closeThread, isOpen, initialInputText, setInitialInputText } = useThreadStore();
  const { currentSession } = useChatSessionStore();
  const { selectedModelId } = useModelContext();
  const { selectedAgentMode } = useAgentModeContext();
  const [message, setMessage] = useState(initialInputText);
  const [pendingUserMessage, setPendingUserMessage] = useState<string | null>(null);
  
  // Create a separate stream state just for the thread
  const { answer, citations, loading, error, statusMessage, stopGeneration, sendThreadReply } = useChatStream();
  
  const messagesEndRef = useRef<HTMLDivElement>(null);

  // Update input text when initialInputText changes
  useEffect(() => {
    setMessage(initialInputText);
  }, [initialInputText]);

  // Auto-scroll to bottom when new messages arrive
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [replies, answer, citations]);

  if (!isOpen || !parentMessage) return null;

  async function onSubmit(e: FormEvent, options: ChatSubmitOptions) {
    e.preventDefault();
    const webSearch = options.webSearch;
    if (!message.trim() || !tenantId || !currentSession?.id || !parentMessage) return;

    const userMessage = message;
    setPendingUserMessage(userMessage);
    setMessage("");
    setInitialInputText(""); // Clear the store state too

    await sendThreadReply({ 
      message: userMessage, 
      tenantId, 
      projectId, 
      sessionId: currentSession.id,
      parentMessageId: parentMessage.id,
      modelId: selectedModelId,
      agentMode: selectedAgentMode,
      webSearch,
    });
    
    setPendingUserMessage(null);

    // Refresh replies to get the persisted message IDs
    useThreadStore.getState().refreshReplies(currentSession.id, parentMessage.id);
    
    // Also trigger a refresh of the main session to update reply counts on the main thread
    useChatSessionStore.getState().refreshCurrentSession();
  }

  return (
    <div className="flex h-full w-full flex-col border-l border-sidebar-border bg-main-bg relative">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-sidebar-border px-4 py-3">
        <h3 className="font-semibold text-sidebar-text">Thread</h3>
        <button 
          onClick={closeThread}
          aria-label="Close thread panel"
          title="Close thread panel"
          className="rounded-lg p-1.5 text-sidebar-text-muted hover:bg-sidebar-hover hover:text-sidebar-text transition-colors"
        >
          <X size={18} />
        </button>
      </div>

      {/* Messages Area */}
      <div className="flex-1 overflow-y-auto px-4 py-6 scroll-smooth">
        <div className="flex flex-col gap-6">
          {/* Parent Message */}
          <div className="pb-6 border-b border-sidebar-border/50 animate-in fade-in slide-in-from-bottom-2 duration-300 delay-75 fill-mode-both motion-reduce:animate-none">
            <MessageBubble message={parentMessage} isThreadMode={true} />
          </div>

          {/* Thread Replies */}
          <div className="flex flex-col gap-2 mt-4 animate-in fade-in slide-in-from-bottom-2 duration-300 delay-150 fill-mode-both motion-reduce:animate-none">
            <span className="text-xs font-semibold uppercase text-sidebar-text-muted mb-2">Replies</span>
            
            {replies.map((reply, i) => (
              <MessageBubble key={reply.id || `reply-${i}`} message={reply} isThreadMode={true} />
            ))}

            {/* Pending & Streaming */}
            {pendingUserMessage && (
              <MessageBubble 
                message={{ id: -1, role: "user", content: pendingUserMessage, created_at: "", parent_message_id: parentMessage.id, reply_count: 0 }} 
                isThreadMode={true} 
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
                      <div className="mb-2 text-xs font-semibold uppercase text-sidebar-text-muted">
                        Sources
                      </div>
                      <div className="grid gap-2 sm:grid-cols-1">
                        {citations.map((citation, idx) => (
                          <CitationCard key={`${citation.source_name}-${idx}`} citation={citation} />
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
        <div ref={messagesEndRef} />
      </div>

      {/* Input Area */}
      <div className="p-4 bg-gradient-to-t from-main-bg via-main-bg to-transparent animate-in fade-in slide-in-from-bottom-4 duration-300 delay-200 fill-mode-both motion-reduce:animate-none">
        {loading && (
          <div className="mb-2 flex items-center justify-between gap-2">
            {statusMessage && (
              <p className="text-xs text-sidebar-text-muted truncate">{statusMessage}</p>
            )}
            <button
              type="button"
              onClick={stopGeneration}
              className="ml-auto shrink-0 rounded-full border border-red-500/40 bg-red-500/10 px-3 py-1 text-xs font-medium text-red-300 hover:bg-red-500/20"
            >
              Stop
            </button>
          </div>
        )}
        <ChatInput
          message={message}
          setMessage={setMessage}
          onSubmit={onSubmit}
          loading={loading}
          disabled={!tenantId}
          agentMode={selectedAgentMode}
          autoFocus={true}
          attachedFiles={[]}
          attachmentsDisabled={true}
          onFilesAdded={() => {}}
          onRemoveFile={() => {}}
        />
        {error && (
          <div className="text-center mt-2">
            <p className="text-xs text-red-500">{error}</p>
          </div>
        )}
      </div>
    </div>
  );
}
