"use client";

import { memo, useMemo } from "react";

import { ChatMarkdown } from "@/components/chat/chat-markdown";
import { splitIncrementalMarkdown } from "@/lib/incremental-markdown";

const MemoBlock = memo(function MemoBlock({ text }: { text: string }) {
  return <ChatMarkdown text={text} />;
});

function StreamingMarkdown({ text }: { text: string }) {
  const { completedBlocks, tail } = useMemo(() => splitIncrementalMarkdown(text), [text]);

  return (
    <>
      {completedBlocks.map((block, index) => (
        <MemoBlock key={index} text={block} />
      ))}
      {tail && <div className="whitespace-pre-wrap">{tail}</div>}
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
