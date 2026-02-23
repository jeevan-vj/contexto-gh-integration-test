import type { Citation } from "@/types";

export function CitationCard({ citation }: { citation: Citation }) {
  const timeTag = citation.start_time != null ? `t=${Math.floor(citation.start_time)}s` : "";
  return (
    <div className="rounded border border-slate-200 bg-white p-3 text-sm">
      <div className="font-medium">{citation.source_name}</div>
      <div className="mt-1 text-slate-600">{citation.snippet}</div>
      {citation.page ? <div className="mt-1 text-xs text-slate-500">Page: {citation.page}</div> : null}
      {timeTag ? <div className="mt-1 text-xs text-slate-500">Timestamp: {timeTag}</div> : null}
    </div>
  );
}
