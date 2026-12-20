import { MessageSquarePlus, FileText, FileCode, Image as ImageIcon, FileSpreadsheet, Download, RotateCcw, Pencil } from "lucide-react";
import type { ChatAttachment, ChatMessageWithThread } from "@/types";
import { getApiBaseUrl } from "@/lib/api-client";
import { memo, useRef, useState } from "react";

import { AgentTrace } from "@/components/chat/agent-trace";
import { ChatMarkdown } from "@/components/chat/chat-markdown";
import { ModeResultPanel } from "@/components/chat/mode-result-panel";

function FormattedText({ text, onReplyClick, message }: { text: string; onReplyClick?: (message: ChatMessageWithThread, selectedText: string) => void; message: ChatMessageWithThread }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [showReplyButton, setShowReplyButton] = useState(false);
  const [buttonPos, setButtonPos] = useState({ top: 0, left: 0 });
  const [selectedText, setSelectedText] = useState("");

  const updateSelection = () => {
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed || !containerRef.current) {
      setShowReplyButton(false);
      return;
    }

    if (
      containerRef.current.contains(selection.anchorNode) &&
      containerRef.current.contains(selection.focusNode)
    ) {
      const selected = selection.toString().trim();
      if (selected) {
        const range = selection.getRangeAt(0);
        const rect = range.getBoundingClientRect();
        const containerRect = containerRef.current.getBoundingClientRect();

        setButtonPos({
          top: rect.top - containerRect.top - 40,
          left: rect.left - containerRect.left + rect.width / 2 - 16,
        });
        setSelectedText(selected);
        setShowReplyButton(true);
      } else {
        setShowReplyButton(false);
      }
    } else {
      setShowReplyButton(false);
    }
  };

  const handleReplySelected = () => {
    if (onReplyClick && selectedText) {
      onReplyClick(message, selectedText);
      setShowReplyButton(false);
      window.getSelection()?.removeAllRanges();
    }
  };

  return (
    <div
      ref={containerRef}
      className="relative"
      onMouseUp={onReplyClick ? updateSelection : undefined}
      onTouchEnd={onReplyClick ? updateSelection : undefined}
    >
      {showReplyButton && onReplyClick && (
        <button
          onMouseDown={(e) => {
            e.preventDefault();
            handleReplySelected();
          }}
          style={{ top: buttonPos.top, left: buttonPos.left }}
          className="absolute z-50 flex items-center gap-1.5 bg-sidebar-hover border border-sidebar-border rounded-lg px-2.5 py-1.5 shadow-md text-xs font-medium text-sidebar-text hover:bg-sidebar-border/50 transition-colors animate-in fade-in zoom-in-95 duration-200"
          title="Reply to selection"
        >
          <MessageSquarePlus size={14} />
          Reply
        </button>
      )}
      <ChatMarkdown text={text} />
    </div>
  );
}

function getAttachmentIcon(contentType: string, filename: string) {
  const ext = filename.split(".").pop()?.toLowerCase() ?? "";
  if (contentType.startsWith("image/")) return <ImageIcon size={14} className="text-violet-400" />;
  if (["py", "js", "ts", "jsx", "tsx", "java", "go", "rs", "html", "css", "sql", "sh", "rb", "cpp", "c", "h"].includes(ext))
    return <FileCode size={14} className="text-emerald-400" />;
  if (["xlsx", "csv"].includes(ext)) return <FileSpreadsheet size={14} className="text-green-400" />;
  return <FileText size={14} className="text-blue-400" />;
}

function AttachmentStrip({ attachments }: { attachments: ChatAttachment[] }) {
  const [lightboxUrl, setLightboxUrl] = useState<string | null>(null);
  const baseUrl = getApiBaseUrl();

  if (!attachments || attachments.length === 0) return null;

  const images = attachments.filter((a) => a.content_type.startsWith("image/"));
  const files = attachments.filter((a) => !a.content_type.startsWith("image/"));

  return (
    <>
      {/* Image thumbnails */}
      {images.length > 0 && (
        <div className="flex flex-wrap gap-2 mb-2">
          {images.map((img) => (
            <button
              key={img.id}
              onClick={() => setLightboxUrl(`${baseUrl}${img.url}`)}
              className="relative group/img rounded-lg overflow-hidden border border-sidebar-border/50 hover:border-sidebar-border transition-colors"
            >
              <img
                src={`${baseUrl}${img.url}`}
                alt={img.filename}
                className="h-24 w-24 object-cover"
              />
              <div className="absolute inset-0 bg-black/0 group-hover/img:bg-black/20 transition-colors" />
            </button>
          ))}
        </div>
      )}

      {/* File badges */}
      {files.length > 0 && (
        <div className="flex flex-wrap gap-1.5 mb-2">
          {files.map((file) => (
            <a
              key={file.id}
              href={`${baseUrl}${file.url}`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 rounded-lg bg-sidebar-hover/50 border border-sidebar-border/50 px-2 py-1 text-xs text-sidebar-text hover:bg-sidebar-hover transition-colors"
            >
              {getAttachmentIcon(file.content_type, file.filename)}
              <span className="max-w-[120px] truncate">{file.filename}</span>
              <Download size={10} className="text-sidebar-text-muted" />
            </a>
          ))}
        </div>
      )}

      {/* Lightbox */}
      {lightboxUrl && (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/80 animate-in fade-in duration-200"
          onClick={() => setLightboxUrl(null)}
        >
          <img
            src={lightboxUrl}
            alt="Preview"
            className="max-h-[85vh] max-w-[90vw] rounded-lg shadow-2xl object-contain"
            onClick={(e) => e.stopPropagation()}
          />
        </div>
      )}
    </>
  );
}

function TurnStatusNote({
  message,
  onRetry,
}: {
  message: ChatMessageWithThread;
  onRetry?: (message: ChatMessageWithThread) => void;
}) {
  const status = message.status ?? "completed";
  switch (status) {
    case "completed":
      return message.answer_revised ? (
        <p
          className="text-xs text-sidebar-text-muted"
          data-testid="answer-revised"
          title="The saved answer differs from the text streamed while it was generated."
        >
          Revised after streaming
        </p>
      ) : null;
    case "interrupted":
      return (
        <p className="text-xs text-amber-300" data-testid="turn-status">
          Stopped. This partial answer is not used as context or saved to memory.
        </p>
      );
    case "streaming":
      return (
        <p className="text-xs text-sidebar-text-muted" data-testid="turn-status">
          Still generating in another window.
        </p>
      );
    case "failed": {
      const canRetry = Boolean(onRetry && message.id && message.id > 0 && message.retryable !== false);
      return (
        <div className="flex items-center gap-3 text-xs" data-testid="turn-status">
          <span className="text-red-400">Failed before the answer completed.</span>
          {canRetry && (
            <button
              type="button"
              onClick={() => onRetry?.(message)}
              className="inline-flex items-center gap-1 text-sidebar-text-muted hover:text-sidebar-text transition-colors"
            >
              <RotateCcw size={12} />
              Retry
            </button>
          )}
        </div>
      );
    }
    default: {
      const unhandled: never = status;
      return unhandled;
    }
  }
}

interface MessageBubbleProps {
  message: ChatMessageWithThread;
  onReplyClick?: (message: ChatMessageWithThread, selectedText?: string) => void;
  onRegenerate?: (message: ChatMessageWithThread) => void;
  onEdit?: (message: ChatMessageWithThread) => void;
  isThreadMode?: boolean;
  isEditing?: boolean;
  editDraft?: string;
  onEditDraftChange?: (value: string) => void;
  onEditSubmit?: () => void;
  onEditCancel?: () => void;
}

export const MessageBubble = memo(function MessageBubble({
  message,
  onReplyClick,
  onRegenerate,
  onEdit,
  isThreadMode = false,
  isEditing = false,
  editDraft = "",
  onEditDraftChange,
  onEditSubmit,
  onEditCancel,
}: MessageBubbleProps) {
  const { role, content, reply_count, attachments } = message;

  if (role === "user") {
    return (
      <div className="group relative flex w-full justify-end mb-4">
        {!isThreadMode && onEdit && message.id && message.id > 0 && !isEditing && (
          <button
            type="button"
            onClick={() => onEdit(message)}
            className="absolute left-0 -translate-x-full top-1/2 -translate-y-1/2 mr-2 opacity-0 group-hover:opacity-100 transition-all duration-200 ease-out motion-reduce:transition-none bg-sidebar-hover border border-sidebar-border rounded-lg p-1.5 shadow-sm text-sidebar-text-muted hover:text-sidebar-text focus:outline-none focus:ring-2 focus:ring-sidebar-border z-10"
            title="Edit message"
          >
            <Pencil size={16} />
          </button>
        )}
        {!isThreadMode && onReplyClick && (
          <button
            onClick={() => onReplyClick(message)}
            className="absolute left-0 -translate-x-full top-1/2 -translate-y-1/2 mr-2 opacity-0 group-hover:opacity-100 transition-all duration-200 ease-out motion-reduce:transition-none hover:-translate-y-1/2 hover:scale-105 active:scale-95 bg-sidebar-hover border border-sidebar-border rounded-lg p-1.5 shadow-sm text-sidebar-text-muted hover:text-sidebar-text focus:outline-none focus:ring-2 focus:ring-sidebar-border z-10"
            title="Reply in thread"
          >
            <MessageSquarePlus size={16} />
          </button>
        )}
        
        <div className="flex flex-col items-end gap-1 relative">
          <div className="max-w-[70%] rounded-2xl bg-sidebar-hover px-4 py-2.5 text-sm text-sidebar-text relative">
            {attachments && attachments.length > 0 && (
              <AttachmentStrip attachments={attachments} />
            )}
            {isEditing ? (
              <div className="space-y-2">
                <textarea
                  value={editDraft}
                  onChange={(e) => onEditDraftChange?.(e.target.value)}
                  className="w-full min-h-[80px] rounded-lg border border-sidebar-border bg-main-bg px-3 py-2 text-sm text-sidebar-text focus:outline-none focus:ring-2 focus:ring-blue-500/40"
                />
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={onEditCancel}
                    className="text-xs text-sidebar-text-muted hover:text-sidebar-text"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={onEditSubmit}
                    className="rounded-lg bg-blue-600/80 px-3 py-1 text-xs font-medium text-white hover:bg-blue-600"
                  >
                    Save & resend
                  </button>
                </div>
              </div>
            ) : (
              <FormattedText text={content} onReplyClick={!isThreadMode ? onReplyClick : undefined} message={message} />
            )}
          </div>
          
          {!isThreadMode && reply_count > 0 && onReplyClick && (
            <button 
              onClick={() => onReplyClick(message)}
              className="text-xs font-medium text-blue-400 hover:text-blue-300 hover:underline mr-2 transition-all duration-200 ease-out active:scale-95 motion-reduce:transition-none"
            >
              {reply_count} {reply_count === 1 ? 'reply' : 'replies'}
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="group relative flex w-full gap-4 mb-6">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-sidebar-border bg-main-bg">
        <span className="text-xs font-bold text-sidebar-text">C</span>
      </div>
      <div className="flex-1 space-y-2 overflow-hidden px-1 text-sm text-sidebar-text leading-relaxed">
        <FormattedText text={content} onReplyClick={!isThreadMode ? onReplyClick : undefined} message={message} />
        {(message.agent_steps?.length || message.verification) && (
          <AgentTrace
            steps={message.agent_steps}
            verification={message.verification}
            className="mt-2"
          />
        )}
        <ModeResultPanel mode={message.agent_mode} summary={message.mode_summary} />
        <TurnStatusNote message={message} onRetry={!isThreadMode ? onRegenerate : undefined} />
        {!isThreadMode && onRegenerate && message.id && message.id > 0 && message.status !== "failed" && (
          <button
            type="button"
            onClick={() => onRegenerate(message)}
            className="inline-flex items-center gap-1 text-xs text-sidebar-text-muted hover:text-sidebar-text transition-colors"
            title="Regenerate response"
          >
            <RotateCcw size={12} />
            Regenerate
          </button>
        )}
        
        {/* Thread Indicator */}
        {!isThreadMode && reply_count > 0 && onReplyClick && (
          <div className="pt-2">
            <button 
              onClick={() => onReplyClick(message)}
              className="flex items-center gap-1.5 text-xs font-medium text-blue-400 hover:text-blue-300 bg-blue-500/10 hover:bg-blue-500/20 px-2.5 py-1.5 rounded-full transition-all duration-200 ease-out active:scale-95 motion-reduce:transition-none border border-blue-500/20 focus:outline-none focus:ring-2 focus:ring-blue-500/30"
            >
              <span>{reply_count} {reply_count === 1 ? 'reply' : 'replies'}</span>
            </button>
          </div>
        )}
      </div>

      {/* Reply Action */}
      {!isThreadMode && onReplyClick && (
        <div className="absolute right-0 top-0 opacity-0 group-hover:opacity-100 transition-all duration-200 ease-out motion-reduce:transition-none hover:-translate-y-0.5 active:scale-95">
          <button
            onClick={() => onReplyClick(message)}
            className="bg-sidebar-hover border border-sidebar-border rounded-lg p-1.5 shadow-sm text-sidebar-text-muted hover:text-sidebar-text focus:outline-none focus:ring-2 focus:ring-sidebar-border"
            title="Reply in thread"
          >
            <MessageSquarePlus size={16} />
          </button>
        </div>
      )}
    </div>
  );
});
