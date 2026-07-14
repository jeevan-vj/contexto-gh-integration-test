"use client";

import { memo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

type ChatMarkdownProps = {
  text: string;
  className?: string;
};

export const ChatMarkdown = memo(function ChatMarkdown({ text, className = "" }: ChatMarkdownProps) {
  return (
    <div
      className={`prose prose-invert prose-sm max-w-none text-sidebar-text ${className}`}
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          p: ({ children }) => <p className="mb-2 last:mb-0 leading-6">{children}</p>,
          ul: ({ children }) => <ul className="mb-2 list-disc pl-5 space-y-1">{children}</ul>,
          ol: ({ children }) => <ol className="mb-2 list-decimal pl-5 space-y-1">{children}</ol>,
          li: ({ children }) => <li className="leading-6">{children}</li>,
          strong: ({ children }) => <strong className="font-semibold text-sidebar-text">{children}</strong>,
          code: ({ className: codeClass, children }) => {
            const isBlock = codeClass?.includes("language-");
            if (isBlock) {
              return (
                <pre className="my-2 overflow-x-auto rounded-lg border border-sidebar-border bg-sidebar-hover/50 p-3 text-xs">
                  <code>{children}</code>
                </pre>
              );
            }
            return (
              <code className="rounded bg-sidebar-hover px-1 py-0.5 text-xs text-emerald-300">
                {children}
              </code>
            );
          },
          a: ({ href, children }) => (
            <a href={href} className="text-blue-400 hover:underline" target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          ),
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
});
