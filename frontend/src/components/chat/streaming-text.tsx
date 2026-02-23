function FormatLine({ line }: { line: string }) {
  const trimmed = line.trim();

  if (!trimmed) {
    return <div className="h-2" />;
  }

  if (trimmed.startsWith("**") && trimmed.endsWith("**")) {
    return (
      <div className="font-semibold text-sidebar-text mt-3 mb-1">
        {trimmed.slice(2, -2)}
      </div>
    );
  }

  if (trimmed.startsWith("• ") || trimmed.startsWith("- ")) {
    const content = trimmed.replace(/^[•\-]\s*/, "");
    return (
      <div className="flex gap-2 pl-2 py-0.5">
        <span className="text-sidebar-muted shrink-0">•</span>
        <span>{content}</span>
      </div>
    );
  }

  if (/^\d+\.\s/.test(trimmed)) {
    const match = trimmed.match(/^(\d+)\.\s*(.*)/);
    if (match) {
      return (
        <div className="flex gap-2 pl-2 py-0.5">
          <span className="text-sidebar-muted shrink-0 w-5">{match[1]}.</span>
          <span>{match[2]}</span>
        </div>
      );
    }
  }

  if (trimmed.startsWith("[KB]")) {
    return (
      <div className="flex gap-2">
        <span className="text-emerald-400 font-medium shrink-0">[KB]</span>
        <span>{trimmed.slice(4).trim()}</span>
      </div>
    );
  }

  if (trimmed.startsWith("[LLM]")) {
    return (
      <div className="flex gap-2 mt-3 pt-2 border-t border-sidebar-border/30">
        <span className="text-blue-400 font-medium shrink-0">[LLM]</span>
        <span className="text-sidebar-muted">{trimmed.slice(5).trim()}</span>
      </div>
    );
  }

  return <div className="py-0.5">{line}</div>;
}

export function StreamingText({ text }: { text: string }) {
  const lines = text.split("\n");

  return (
    <div className="text-sm leading-6 text-sidebar-text space-y-0.5">
      {lines.map((line, idx) => (
        <FormatLine key={idx} line={line} />
      ))}
    </div>
  );
}
