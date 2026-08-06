import { useEffect, useId, useRef, useState } from "react";
import { Globe2, Paperclip, Plus } from "lucide-react";

interface ChatToolMenuProps {
  disabled: boolean;
  fileUploadDisabled: boolean;
  fileUploadDisabledReason?: string;
  webSearchSelected: boolean;
  strictPolicy: boolean;
  onFileSelect: () => void;
  onWebSearchSelect: () => void;
}

export function ChatToolMenu({
  disabled,
  fileUploadDisabled,
  fileUploadDisabledReason,
  webSearchSelected,
  strictPolicy,
  onFileSelect,
  onWebSearchSelect,
}: ChatToolMenuProps) {
  const [open, setOpen] = useState(false);
  const menuId = useId();
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;

    const handlePointerDown = (event: PointerEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };

    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);

  const chooseFiles = () => {
    setOpen(false);
    onFileSelect();
  };

  const chooseWebSearch = () => {
    setOpen(false);
    onWebSearchSelect();
  };

  return (
    <div ref={containerRef} className="relative mb-1 shrink-0">
      {open ? (
        <div
          id={menuId}
          role="menu"
          aria-label="Chat tools"
          className="absolute bottom-full left-0 z-30 mb-2 w-72 overflow-hidden rounded-xl border border-sidebar-border bg-sidebar-bg p-1.5 shadow-2xl"
        >
          <button
            type="button"
            role="menuitem"
            onClick={chooseFiles}
            disabled={disabled || fileUploadDisabled}
            className="flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-sidebar-text outline-none transition-colors hover:bg-sidebar-hover focus-visible:ring-2 focus-visible:ring-blue-400/70 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Paperclip size={18} className="shrink-0 text-sidebar-text-muted" />
            <span className="min-w-0">
              <span className="block text-sm font-medium">Add photos &amp; files</span>
              <span className="block text-xs text-sidebar-text-muted">
                {fileUploadDisabled
                  ? (fileUploadDisabledReason ?? "Attachment limit reached")
                  : "Upload from your computer"}
              </span>
            </span>
          </button>
          <button
            type="button"
            role="menuitem"
            aria-pressed={webSearchSelected}
            onClick={chooseWebSearch}
            disabled={disabled || strictPolicy}
            className="flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-sidebar-text outline-none transition-colors hover:bg-sidebar-hover focus-visible:ring-2 focus-visible:ring-blue-400/70 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Globe2 size={18} className="shrink-0 text-sky-400" />
            <span className="min-w-0">
              <span className="block text-sm font-medium">Web search</span>
              <span className="block text-xs text-sidebar-text-muted">
                {strictPolicy
                  ? "Unavailable in strict policy mode"
                  : "Combine Contexto knowledge with current web sources"}
              </span>
            </span>
          </button>
        </div>
      ) : null}
      <button
        ref={triggerRef}
        type="button"
        aria-label="Open chat tools"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        onClick={() => setOpen((current) => !current)}
        disabled={disabled}
        className="flex h-8 w-8 items-center justify-center rounded-full text-sidebar-text-muted outline-none transition-colors hover:bg-sidebar-hover hover:text-sidebar-text focus-visible:ring-2 focus-visible:ring-blue-400/70 disabled:cursor-not-allowed disabled:opacity-40"
      >
        <Plus size={19} />
      </button>
    </div>
  );
}
