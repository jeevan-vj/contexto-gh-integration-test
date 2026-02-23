export function MessageBubble({ role, text }: { role: "user" | "assistant"; text: string }) {
  const base = "max-w-3xl rounded px-3 py-2 text-sm";
  const style = role === "user" ? "self-end bg-blue-600 text-white" : "self-start border border-slate-200 bg-white text-slate-900";

  return <div className={`${base} ${style}`}>{text}</div>;
}
