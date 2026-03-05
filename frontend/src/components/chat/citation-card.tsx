import type { Citation } from "@/types";
import { Code, ExternalLink, FileText, Video } from "lucide-react";

export function CitationCard({ citation }: { citation: Citation }) {
  const timeTag = citation.start_time != null ? `t=${Math.floor(citation.start_time)}s` : "";
  const isVideo = citation.source_name.toLowerCase().endsWith(".mp4") || citation.start_time != null;
  const isCode = citation.source_type === "source_code";
  const hasUrl = !!citation.source_url;

  const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
  const documentUrl = citation.source_url ? `${baseUrl}${citation.source_url}` : undefined;

  const lineRange =
    citation.start_line != null && citation.end_line != null
      ? `L${citation.start_line}\u2013${citation.end_line}`
      : citation.start_line != null
        ? `L${citation.start_line}`
        : "";

  const icon = isCode ? (
    <Code size={14} className="text-emerald-400" />
  ) : isVideo ? (
    <Video size={14} className="text-blue-400" />
  ) : (
    <FileText size={14} className="text-amber-400" />
  );

  const content = (
    <>
      <div className="flex items-center gap-2 text-sidebar-text font-medium text-xs">
        {icon}
        <span className={`truncate flex-1 ${isCode ? "font-mono" : ""}`}>
          {isCode && citation.file_path ? citation.file_path : citation.source_name}
        </span>
        {hasUrl && <ExternalLink size={12} className="text-sidebar-text-muted opacity-0 group-hover:opacity-100 transition-opacity" />}
      </div>

      {isCode ? (
        <pre className="mt-1 line-clamp-3 overflow-x-auto rounded bg-black/20 px-2 py-1 text-[11px] text-sidebar-text-muted">
          <code>{citation.snippet}</code>
        </pre>
      ) : (
        <div className="line-clamp-2 text-xs text-sidebar-text-muted">
          {citation.snippet}
        </div>
      )}

      {(citation.page || timeTag || lineRange) && (
        <div className="mt-1 flex items-center gap-2 text-[10px] text-sidebar-text-muted">
          {citation.page && <span>Page {citation.page}</span>}
          {timeTag && <span>{timeTag}</span>}
          {lineRange && (
            <span className="rounded bg-emerald-500/10 px-1.5 py-0.5 font-mono text-emerald-400">
              {lineRange}
            </span>
          )}
          {isCode && citation.language && (
            <span className="rounded bg-white/5 px-1.5 py-0.5 uppercase">
              {citation.language}
            </span>
          )}
        </div>
      )}
    </>
  );

  if (hasUrl && documentUrl) {
    return (
      <a
        href={documentUrl}
        target="_blank"
        rel="noopener noreferrer"
        className="group flex cursor-pointer flex-col gap-1 rounded-xl border border-input-border bg-input-bg p-3 transition-colors hover:bg-sidebar-hover"
      >
        {content}
      </a>
    );
  }

  return (
    <div className="group flex cursor-pointer flex-col gap-1 rounded-xl border border-input-border bg-input-bg p-3 transition-colors hover:bg-sidebar-hover">
      {content}
    </div>
  );
}
