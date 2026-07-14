"use client";

import { memo, useMemo } from "react";

import { ChatMarkdown } from "@/components/chat/chat-markdown";

const MemoBlock = memo(function MemoBlock({ text }: { text: string }) {
  return <ChatMarkdown text={text} />;
});

function StreamingMarkdown({ text }: { text: string }) {
  const blocks = useMemo(() => {
    if (!text) return [];
    return text.split(/\n{2,}/);
  }, [text]);

  return (
    <>
      {blocks.map((block, index) => (
        <MemoBlock key={index} text={block} />
      ))}
    </>
  );
}

export function StreamingText({ text }: { text: string }) {
  return (
    <div aria-live="polite" aria-atomic="false" className="text-sm leading-6 text-sidebar-text">
      <StreamingMarkdown text={text} />
    </div>
  );
}
