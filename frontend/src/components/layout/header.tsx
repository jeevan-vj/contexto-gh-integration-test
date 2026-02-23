import { ContextSelector } from "@/components/layout/context-selector";

export function Header() {
  return (
    <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3">
      <h1 className="text-lg font-semibold">Contexto</h1>
      <ContextSelector />
    </header>
  );
}
