import Link from "next/link";

export function Sidebar() {
  return (
    <aside className="w-56 border-r border-slate-200 bg-white p-3">
      <nav className="space-y-2 text-sm">
        <Link className="block rounded px-2 py-1 hover:bg-slate-100" href="/dashboard">
          Chat
        </Link>
        <Link className="block rounded px-2 py-1 hover:bg-slate-100" href="/dashboard/ingest">
          Ingestion
        </Link>
      </nav>
    </aside>
  );
}
