import type { Citation } from "@/types";
import { ExternalLink, FileText, Video } from "lucide-react";

export function CitationCard({ citation }: { citation: Citation }) {
  const timeTag = citation.start_time != null ? `t=${Math.floor(citation.start_time)}s` : "";
  const isVideo = citation.source_name.toLowerCase().endsWith(".mp4") || citation.start_time != null;
  const hasUrl = !!citation.source_url;

  const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
  const documentUrl = citation.source_url ? `${baseUrl}${citation.source_url}` : undefined;

  const content = (
    <>
      <div className="flex items-center gap-2 text-sidebar-text font-medium text-xs">
        {isVideo ? <Video size={14} className="text-blue-400" /> : <FileText size={14} className="text-amber-400" />}
        <span className="truncate flex-1">{citation.source_name}</span>
        {hasUrl && <ExternalLink size={12} className="text-sidebar-text-muted opacity-0 group-hover:opacity-100 transition-opacity" />}
      </div>
      <div className="line-clamp-2 text-xs text-sidebar-text-muted">
        {citation.snippet}
      </div>
      {(citation.page || timeTag) && (
        <div className="mt-1 flex items-center gap-2 text-[10px] text-sidebar-text-muted">
          {citation.page && <span>Page {citation.page}</span>}
          {timeTag && <span>{timeTag}</span>}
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
