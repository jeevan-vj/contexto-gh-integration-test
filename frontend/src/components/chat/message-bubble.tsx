import { MessageSquarePlus } from "lucide-react";
import type { ChatMessageWithThread } from "@/types";
import { useEffect, useRef, useState } from "react";

function FormattedText({ text, onReplyClick, message }: { text: string; onReplyClick?: (message: ChatMessageWithThread, selectedText: string) => void; message: ChatMessageWithThread }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [showReplyButton, setShowReplyButton] = useState(false);
  const [buttonPos, setButtonPos] = useState({ top: 0, left: 0 });
  const [selectedText, setSelectedText] = useState("");

  useEffect(() => {
    const handleSelection = () => {
      const selection = window.getSelection();
      if (!selection || selection.isCollapsed || !containerRef.current) {
        setShowReplyButton(false);
        return;
      }

      // Check if the selection is within this specific message bubble
      if (containerRef.current.contains(selection.anchorNode) && containerRef.current.contains(selection.focusNode)) {
        const text = selection.toString().trim();
        if (text) {
          const range = selection.getRangeAt(0);
          const rect = range.getBoundingClientRect();
          const containerRect = containerRef.current.getBoundingClientRect();

          setButtonPos({
            top: rect.top - containerRect.top - 40, // Position above the selection
            left: rect.left - containerRect.left + (rect.width / 2) - 16 // Center horizontally
          });
          setSelectedText(text);
          setShowReplyButton(true);
        } else {
          setShowReplyButton(false);
        }
      } else {
        setShowReplyButton(false);
      }
    };

    document.addEventListener("selectionchange", handleSelection);
    return () => document.removeEventListener("selectionchange", handleSelection);
  }, []);

  const handleReplySelected = () => {
    if (onReplyClick && selectedText) {
      onReplyClick(message, selectedText);
      setShowReplyButton(false);
      window.getSelection()?.removeAllRanges();
    }
  };

  const lines = text.split("\n");
  
  return (
    <div ref={containerRef} className="space-y-1 relative">
      {/* Floating Reply Button for Text Selection */}
      {showReplyButton && onReplyClick && (
        <button
          onMouseDown={(e) => {
            e.preventDefault(); // Prevent selection from clearing before click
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

      {lines.map((line, idx) => {
        const trimmed = line.trim();
        
        if (!trimmed) {
          return <div key={idx} className="h-2" />;
        }
        
        if (trimmed.startsWith("**") && trimmed.endsWith("**")) {
          return (
            <div key={idx} className="font-semibold text-sidebar-text mt-3 mb-1">
              {trimmed.slice(2, -2)}
            </div>
          );
        }
        
        if (trimmed.startsWith("• ") || trimmed.startsWith("- ") || /^\d+\.\s/.test(trimmed)) {
          const content = trimmed.replace(/^[•\-]\s*/, "").replace(/^\d+\.\s*/, "");
          const prefix = trimmed.match(/^[•\-]|\d+\./)?.[0] || "•";
          return (
            <div key={idx} className="flex gap-2 pl-2">
              <span className="text-sidebar-muted shrink-0 w-4">{prefix}</span>
              <span>{content}</span>
            </div>
          );
        }
        
        if (trimmed.startsWith("[KB]")) {
          return (
            <div key={idx} className="flex gap-2">
              <span className="text-green-500 font-medium shrink-0">[KB]</span>
              <span>{trimmed.slice(4).trim()}</span>
            </div>
          );
        }
        
        if (trimmed.startsWith("[LLM]")) {
          return (
            <div key={idx} className="flex gap-2 mt-2 pt-2 border-t border-sidebar-border/50">
              <span className="text-blue-400 font-medium shrink-0">[LLM]</span>
              <span className="text-sidebar-muted">{trimmed.slice(5).trim()}</span>
            </div>
          );
        }
        
        return <div key={idx}>{line}</div>;
      })}
    </div>
  );
}

interface MessageBubbleProps {
  message: ChatMessageWithThread;
  onReplyClick?: (message: ChatMessageWithThread, selectedText?: string) => void;
  isThreadMode?: boolean;
}

export function MessageBubble({ message, onReplyClick, isThreadMode = false }: MessageBubbleProps) {
  const { role, content, reply_count } = message;

  if (role === "user") {
    return (
      <div className="group relative flex w-full justify-end mb-4">
        {/* Reply Action */}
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
            <FormattedText text={content} onReplyClick={!isThreadMode ? onReplyClick : undefined} message={message} />
          </div>
          
          {/* Thread Indicator */}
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
}
