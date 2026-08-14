import type { Citation } from "@/types";
import { memo } from "react";
import {
  Code,
  ExternalLink,
  FileText,
  Video,
  Github,
  GitPullRequest,
  CircleDot,
  BookOpen,
  MessageSquare,
  Globe,
} from "lucide-react";

function isGitHubType(type: string): boolean {
  return type.startsWith("github_");
}

function isExternalUrl(url: string | null | undefined): boolean {
  return !!url && (url.startsWith("https://") || url.startsWith("http://"));
}

function StateBadge({ state }: { state: string }) {
  const styles: Record<string, string> = {
    open: "bg-green-600/20 text-green-400",
    closed: "bg-red-600/20 text-red-400",
    merged: "bg-purple-600/20 text-purple-400",
  };
  return (
    <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-medium ${styles[state] || "bg-white/10 text-sidebar-text-muted"}`}>
      {state}
    </span>
  );
}

function getIcon(citation: Citation) {
  switch (citation.source_type) {
    case "github_issue":
      return <CircleDot size={14} className="text-green-400" />;
    case "github_pr":
      return <GitPullRequest size={14} className="text-purple-400" />;
    case "github_wiki":
      return <BookOpen size={14} className="text-blue-400" />;
    case "github_discussion":
      return <MessageSquare size={14} className="text-yellow-400" />;
    case "github_commit":
      return <Github size={14} className="text-gray-300" />;
    case "web_search":
      return <Globe size={14} className="text-cyan-400" />;
    case "source_code":
      return citation.repo
        ? <Github size={14} className="text-gray-300" />
        : <Code size={14} className="text-emerald-400" />;
    default:
      if (citation.source_name?.toLowerCase().endsWith(".mp4") || citation.start_time != null) {
        return <Video size={14} className="text-blue-400" />;
      }
      return <FileText size={14} className="text-amber-400" />;
  }
}

function getDisplayName(citation: Citation): string {
  if (citation.source_type === "github_issue" && citation.repo && citation.issue_number) {
    return `${citation.repo}#${citation.issue_number}`;
  }
  if (citation.source_type === "github_pr" && citation.repo && citation.pr_number) {
    return `${citation.repo}#${citation.pr_number}`;
  }
  if (citation.source_type === "github_wiki" && citation.repo) {
    const page = citation.source_name?.split("/wiki/")[1] || citation.source_name;
    return `${citation.repo}/wiki/${page}`;
  }
  if (citation.source_type === "github_discussion" && citation.repo) {
    return citation.source_name || citation.repo;
  }
  if (citation.source_type === "source_code" && citation.file_path) {
    return citation.file_path;
  }
  return citation.source_name;
}

function getTypeLabel(type: string): string | null {
  switch (type) {
    case "github_issue": return "Issue";
    case "github_pr": return "PR";
    case "github_wiki": return "Wiki";
    case "github_discussion": return "Discussion";
    case "github_commit": return "Commit";
    case "sharepoint_page": return "SharePoint page";
    case "teams_thread": return "Teams thread";
    case "onenote_page": return "OneNote page";
    case "web_search": return "Web";
    default: return null;
  }
}

export const CitationCard = memo(function CitationCard({ citation }: { citation: Citation }) {
  const icon = getIcon(citation);
  const displayName = getDisplayName(citation);
  const typeLabel = getTypeLabel(citation.source_type);
  const isGH = isGitHubType(citation.source_type);
  const isCode = citation.source_type === "source_code";
  const isVideo = citation.source_name?.toLowerCase().endsWith(".mp4") || citation.start_time != null;

  const useDirectUrl = citation.source_type === "web_search"
    ? citation.source_url?.startsWith("https://") === true
    : isExternalUrl(citation.source_url);
  const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
  const linkUrl = useDirectUrl
    ? citation.source_url!
    : citation.source_url
      ? `${baseUrl}${citation.source_url}`
      : undefined;

  const timeTag = citation.start_time != null ? `t=${Math.floor(citation.start_time)}s` : "";
  const lineRange =
    citation.start_line != null && citation.end_line != null
      ? `L${citation.start_line}\u2013${citation.end_line}`
      : citation.start_line != null
        ? `L${citation.start_line}`
        : "";

  const content = (
    <>
      {/* Header row */}
      <div className="flex items-center gap-2 text-sidebar-text font-medium text-xs">
        {icon}
        {typeLabel && (
          <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] font-medium text-sidebar-text-muted">
            {typeLabel}
          </span>
        )}
        <span className={`truncate flex-1 ${isCode || isGH ? "font-mono" : ""}`}>
          {displayName}
        </span>
        {citation.state && <StateBadge state={citation.state} />}
        {linkUrl && (
          <ExternalLink size={12} className="text-sidebar-text-muted opacity-0 group-hover:opacity-100 transition-opacity" />
        )}
      </div>

      {/* Repo badge for source_code from GitHub */}
      {isCode && citation.repo && (
        <div className="flex items-center gap-1.5 mt-1">
          <Github size={10} className="text-sidebar-text-muted" />
          <span className="text-[10px] text-sidebar-text-muted font-mono">{citation.repo}</span>
        </div>
      )}

      {/* Snippet */}
      {isCode ? (
        <pre className="mt-1 line-clamp-3 overflow-x-auto rounded bg-black/20 px-2 py-1 text-[11px] text-sidebar-text-muted">
          <code>{citation.snippet}</code>
        </pre>
      ) : (
        <div className="line-clamp-2 mt-1 text-xs text-sidebar-text-muted">
          {citation.snippet}
        </div>
      )}

      {/* Footer metadata */}
      <div className="mt-1 flex items-center gap-2 text-[10px] text-sidebar-text-muted flex-wrap">
        {(citation.tenant_name || citation.project_name) && (
          <span className="rounded bg-blue-500/10 px-1.5 py-0.5 text-blue-300">
            {[citation.tenant_name, citation.project_name].filter(Boolean).join(" / ")}
          </span>
        )}
        {citation.author && (
          <span className="flex items-center gap-0.5">
            @{citation.author}
          </span>
        )}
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
        {(isGH || (isCode && citation.repo)) && citation.source_url && (
          <span className="text-accent">View on GitHub</span>
        )}
      </div>
    </>
  );

  if (linkUrl) {
    return (
      <a
        href={linkUrl}
        target="_blank"
        rel="noopener noreferrer"
        className="group flex cursor-pointer flex-col gap-1 rounded-xl border border-input-border bg-input-bg p-3 transition-colors hover:bg-sidebar-hover"
      >
        {content}
      </a>
    );
  }

  return (
    <div className="group flex flex-col gap-1 rounded-xl border border-input-border bg-input-bg p-3">
      {content}
    </div>
  );
});
