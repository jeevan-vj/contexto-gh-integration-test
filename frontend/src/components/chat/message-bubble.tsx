function FormattedText({ text }: { text: string }) {
  const lines = text.split("\n");
  
  return (
    <div className="space-y-1">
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

export function MessageBubble({ role, text }: { role: "user" | "assistant"; text: string }) {
  if (role === "user") {
    return (
      <div className="flex w-full justify-end mb-4">
        <div className="max-w-[70%] rounded-2xl bg-sidebar-hover px-4 py-2.5 text-sm text-sidebar-text">
          {text}
        </div>
      </div>
    );
  }

  return (
    <div className="flex w-full gap-4 mb-6">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-sidebar-border bg-main-bg">
        <span className="text-xs font-bold text-sidebar-text">C</span>
      </div>
      <div className="flex-1 space-y-2 overflow-hidden px-1 text-sm text-sidebar-text leading-relaxed">
        <FormattedText text={text} />
      </div>
    </div>
  );
}
