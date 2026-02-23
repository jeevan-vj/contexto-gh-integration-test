import { FormEvent, useRef, useEffect } from "react";
import { Paperclip, Mic, ArrowUp } from "lucide-react";

interface ChatInputProps {
  message: string;
  setMessage: (val: string) => void;
  onSubmit: (e: FormEvent) => void;
  loading: boolean;
  disabled: boolean;
  autoFocus?: boolean;
}

export function ChatInput({ message, setMessage, onSubmit, loading, disabled, autoFocus }: ChatInputProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // Auto-resize textarea
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 200)}px`;
    }
  }, [message]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      onSubmit(e as unknown as FormEvent);
    }
  };

  return (
    <form 
      onSubmit={onSubmit} 
      className="relative flex w-full max-w-3xl items-end gap-2 rounded-2xl bg-input-bg border border-input-border p-2 focus-within:ring-1 focus-within:ring-sidebar-border shadow-sm mx-auto"
    >
      <button 
        type="button"
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sidebar-text-muted hover:bg-sidebar-hover hover:text-sidebar-text transition-colors mb-1"
        disabled={disabled}
      >
        <Paperclip size={18} />
      </button>

      <textarea
        ref={textareaRef}
        className="max-h-[200px] min-h-[40px] flex-1 resize-none bg-transparent py-2.5 px-2 text-sm text-sidebar-text placeholder-sidebar-text-muted outline-none"
        placeholder="What can I help with?"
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
          className="flex h-8 w-8 items-center justify-center rounded-full text-sidebar-text-muted hover:bg-sidebar-hover hover:text-sidebar-text transition-colors"
          disabled={disabled}
        >
          <Mic size={18} />
        </button>
        <button 
          type="submit"
          disabled={loading || disabled || !message.trim()}
          className="flex h-8 w-8 items-center justify-center rounded-full bg-sidebar-text text-main-bg transition-all disabled:opacity-30 disabled:cursor-not-allowed hover:opacity-80"
        >
          <ArrowUp size={18} className="stroke-[3]" />
        </button>
      </div>
    </form>
  );
}
