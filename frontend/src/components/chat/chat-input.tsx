import { FormEvent, useRef, useEffect, useCallback, useState, DragEvent } from "react";
import { Mic, ArrowUp, X, FileText, FileCode, Globe2, Image as ImageIcon, FileSpreadsheet } from "lucide-react";

import { ChatToolMenu } from "@/components/chat/chat-tool-menu";
import type { AgentMode } from "@/types";

const ACCEPTED_FILE_TYPES =
  "image/*,.pdf,.txt,.md,.csv,.json,.py,.js,.ts,.jsx,.tsx,.java,.go,.rs,.html,.css,.xml,.yaml,.yml,.toml,.sql,.sh,.rb,.cpp,.c,.h,.xlsx,.log";

const MAX_ATTACHMENTS = 5;

interface AttachedFile {
  file: File;
  previewUrl?: string;
}

interface ChatInputProps {
  message: string;
  setMessage: (val: string) => void;
  onSubmit: (e: FormEvent, options: ChatSubmitOptions) => void;
  loading: boolean;
  disabled: boolean;
  agentMode?: AgentMode;
  autoFocus?: boolean;
  attachedFiles: AttachedFile[];
  attachmentsDisabled?: boolean;
  attachmentsDisabledReason?: string;
  onFilesAdded: (files: File[]) => void;
  onRemoveFile: (index: number) => void;
  uploading?: boolean;
}

export interface ChatSubmitOptions {
  webSearch: boolean;
}

function getFileIcon(file: File) {
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  if (file.type.startsWith("image/")) return <ImageIcon size={14} className="text-violet-400" />;
  if (["py", "js", "ts", "jsx", "tsx", "java", "go", "rs", "html", "css", "sql", "sh", "rb", "cpp", "c", "h"].includes(ext))
    return <FileCode size={14} className="text-emerald-400" />;
  if (["xlsx", "csv"].includes(ext)) return <FileSpreadsheet size={14} className="text-green-400" />;
  return <FileText size={14} className="text-blue-400" />;
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes}B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)}KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)}MB`;
}

export function ChatInput({
  message,
  setMessage,
  onSubmit,
  loading,
  disabled,
  agentMode,
  autoFocus,
  attachedFiles,
  attachmentsDisabled,
  attachmentsDisabledReason,
  onFilesAdded,
  onRemoveFile,
  uploading,
}: ChatInputProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [webSearch, setWebSearch] = useState(false);
  const strictPolicy = agentMode === "policy_compliance";

  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 200)}px`;
    }
  }, [message]);

  useEffect(() => {
    if (strictPolicy) setWebSearch(false);
  }, [strictPolicy]);

  const handleSubmit = (e: FormEvent) => {
    const options = { webSearch };
    setWebSearch(false);
    onSubmit(e, options);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSubmit(e as unknown as FormEvent);
    }
  };

  const handleFileSelect = useCallback(() => {
    fileInputRef.current?.click();
  }, []);

  const handleFileInputChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      const files = Array.from(e.target.files || []);
      if (files.length > 0) {
        onFilesAdded(files);
      }
      if (fileInputRef.current) fileInputRef.current.value = "";
    },
    [onFilesAdded]
  );

  const handleDragOver = useCallback((e: DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(true);
  }, []);

  const handleDragLeave = useCallback((e: DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  }, []);

  const handleDrop = useCallback(
    (e: DragEvent) => {
      e.preventDefault();
      e.stopPropagation();
      setIsDragging(false);
      const files = Array.from(e.dataTransfer.files);
      if (files.length > 0) {
        onFilesAdded(files);
      }
    },
    [onFilesAdded]
  );

  const hasAttachments = attachedFiles.length > 0;
  const canSend = !loading && !disabled && !uploading && (message.trim() || hasAttachments);

  return (
    <form
      onSubmit={handleSubmit}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={`relative flex w-full max-w-3xl flex-col rounded-2xl bg-input-bg border border-input-border focus-within:ring-1 focus-within:ring-sidebar-border shadow-sm mx-auto transition-colors ${
        isDragging ? "ring-2 ring-blue-500/50 border-blue-500/50 bg-blue-500/5" : ""
      }`}
    >
      <input
        ref={fileInputRef}
        type="file"
        className="hidden"
        accept={ACCEPTED_FILE_TYPES}
        multiple
        onChange={handleFileInputChange}
        title="Attach files"
        aria-label="Attach files"
      />

      {/* Drag overlay */}
      {isDragging && (
        <div className="absolute inset-0 z-10 flex items-center justify-center rounded-2xl bg-blue-500/10 border-2 border-dashed border-blue-400/50">
          <p className="text-sm font-medium text-blue-400">Drop files here</p>
        </div>
      )}

      {/* Attachment preview strip */}
      {hasAttachments && (
        <div className="flex flex-wrap gap-2 px-3 pt-2.5 pb-1">
          {attachedFiles.map((af, idx) => (
            <div
              key={`${af.file.name}-${idx}`}
              className="group/att relative flex items-center gap-1.5 rounded-lg bg-sidebar-hover/70 border border-sidebar-border/50 px-2 py-1.5 text-xs"
            >
              {af.previewUrl ? (
                <img
                  src={af.previewUrl}
                  alt={af.file.name}
                  className="h-8 w-8 rounded object-cover"
                />
              ) : (
                getFileIcon(af.file)
              )}
              <div className="flex flex-col max-w-[120px]">
                <span className="truncate text-sidebar-text font-medium">{af.file.name}</span>
                <span className="text-sidebar-text-muted text-[10px]">{formatFileSize(af.file.size)}</span>
              </div>
              <button
                type="button"
                onClick={() => onRemoveFile(idx)}
                title="Remove file"
                className="ml-1 rounded-full p-0.5 text-sidebar-text-muted hover:bg-sidebar-border hover:text-sidebar-text transition-colors opacity-0 group-hover/att:opacity-100"
              >
                <X size={12} />
              </button>
            </div>
          ))}
          {uploading && (
            <div className="flex items-center gap-1.5 px-2 py-1.5 text-xs text-sidebar-text-muted">
              <div className="h-3 w-3 rounded-full border-2 border-sidebar-text-muted border-t-transparent animate-spin" />
              Uploading...
            </div>
          )}
        </div>
      )}

      {webSearch && (
        <div className="flex px-3 pt-2.5">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-sky-400/40 bg-sky-400/10 px-2.5 py-1 text-xs font-medium text-sky-300">
            <Globe2 size={13} />
            Web search
            <button
              type="button"
              onClick={() => setWebSearch(false)}
              disabled={loading || disabled}
              aria-label="Remove web search"
              className="-mr-1 rounded-full p-0.5 text-sky-300 outline-none transition-colors hover:bg-sky-300/15 hover:text-sky-100 focus-visible:ring-2 focus-visible:ring-sky-300/70 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <X size={12} />
            </button>
          </span>
        </div>
      )}

      {/* Input row */}
      <div className="flex items-end gap-2 p-2">
        <ChatToolMenu
          disabled={disabled || loading || Boolean(uploading)}
          fileUploadDisabled={Boolean(attachmentsDisabled) || attachedFiles.length >= MAX_ATTACHMENTS}
          fileUploadDisabledReason={
            attachmentsDisabled
              ? (attachmentsDisabledReason || "Attachments are unavailable")
              : undefined
          }
          webSearchSelected={webSearch}
          strictPolicy={strictPolicy}
          onFileSelect={handleFileSelect}
          onWebSearchSelect={() => setWebSearch(true)}
        />

        <textarea
          ref={textareaRef}
          className="max-h-[200px] min-h-[40px] flex-1 resize-none bg-transparent py-2.5 px-2 text-sm text-sidebar-text placeholder-sidebar-text-muted outline-none"
          placeholder={hasAttachments ? "Add a message or send with files..." : "What can I help with?"}
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={disabled}
          autoFocus={autoFocus}
          rows={1}
        />

        <div className="flex shrink-0 items-center gap-2 mb-1">
          <button
            type="button"
            title="Voice input"
            className="flex h-8 w-8 items-center justify-center rounded-full text-sidebar-text-muted hover:bg-sidebar-hover hover:text-sidebar-text transition-colors"
            disabled={disabled}
          >
            <Mic size={18} />
          </button>
          <button
            type="submit"
            title="Send message"
            disabled={!canSend}
            className="flex h-8 w-8 items-center justify-center rounded-full bg-sidebar-text text-main-bg transition-all disabled:opacity-30 disabled:cursor-not-allowed hover:opacity-80"
          >
            <ArrowUp size={18} className="stroke-[3]" />
          </button>
        </div>
      </div>
    </form>
  );
}
