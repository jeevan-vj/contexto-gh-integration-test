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

  // Assistant
  return (
    <div className="flex w-full gap-4 mb-6">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-sidebar-border bg-main-bg">
        <span className="text-xs font-bold text-sidebar-text">C</span>
      </div>
      <div className="flex-1 space-y-2 overflow-hidden px-1 text-sm text-sidebar-text leading-relaxed">
        {text}
      </div>
    </div>
  );
}
