"use client";

import { FormEvent, useState } from "react";

import { getToken } from "@/lib/auth";
import { useTenantContext } from "@/hooks/use-tenant-context";

const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

type SourceType = "documents" | "videos" | "emails" | "source-code";
type CodeInputMode = "zip" | "git";

const FILE_HINTS: Record<SourceType, string> = {
  documents: "PDF, TXT, or Markdown files",
  videos: "MP4, WebM, or other video files",
  emails: "EML or MSG email files",
  "source-code": "ZIP archive containing source code",
};

const ACCEPT_MAP: Record<SourceType, string | undefined> = {
  documents: ".pdf,.txt,.md,.markdown",
  videos: "video/*",
  emails: ".eml,.msg",
  "source-code": ".zip",
};

export default function IngestPage() {
  const { tenantId, projectId } = useTenantContext();
  const [sourceType, setSourceType] = useState<SourceType>("documents");
  const [codeInputMode, setCodeInputMode] = useState<CodeInputMode>("git");
  const [file, setFile] = useState<File | null>(null);
  const [repoName, setRepoName] = useState("");
  const [repoUrl, setRepoUrl] = useState("");
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(false);

  const isGitMode = sourceType === "source-code" && codeInputMode === "git";
  const canSubmit = isGitMode
    ? !!repoUrl.trim() && !!tenantId && !!projectId
    : !!file && !!tenantId && !!projectId;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!tenantId || !projectId) {
      setStatus("Select tenant and project first");
      return;
    }

    setLoading(true);
    setStatus("");

    try {
      let response: Response;

      if (isGitMode) {
        response = await fetch(`${apiBase}/api/ingest/source-code-git`, {
          method: "POST",
          headers: {
            Authorization: `Bearer ${getToken()}`,
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            tenant_id: tenantId,
            project_id: projectId,
            repo_url: repoUrl.trim(),
            repo_name: repoName.trim(),
          }),
        });
      } else {
        if (!file) {
          setStatus("Select a file first");
          return;
        }
        const formData = new FormData();
        formData.append("tenant_id", String(tenantId));
        formData.append("project_id", String(projectId));
        formData.append("file", file);
        if (sourceType === "source-code" && repoName.trim()) {
          formData.append("repo_name", repoName.trim());
        }
        response = await fetch(`${apiBase}/api/ingest/${sourceType}`, {
          method: "POST",
          headers: { Authorization: `Bearer ${getToken()}` },
          body: formData,
        });
      }

      if (!response.ok) {
        const text = await response.text();
        setStatus(`Failed: ${text}`);
        return;
      }

      const data = (await response.json()) as { job_id: number; status: string };
      setStatus(`Job #${data.job_id}: ${data.status}`);
    } finally {
      setLoading(false);
    }
  }

  const inputClasses =
    "w-full rounded-xl border border-input-border bg-main-bg px-4 py-2.5 text-sm text-sidebar-text outline-none focus:border-sidebar-border focus:ring-1 focus:ring-sidebar-border transition-colors placeholder:text-sidebar-text-muted/50";

  return (
    <div className="flex h-full flex-col p-4 pt-10">
      <div className="mx-auto w-full max-w-xl rounded-2xl border border-input-border bg-input-bg p-6 shadow-sm">
        <h2 className="mb-6 text-xl font-semibold text-sidebar-text">Ingest Data</h2>
        <form onSubmit={onSubmit} className="space-y-4">
          {/* Source type selector */}
          <div>
            <label className="mb-1.5 block text-sm font-medium text-sidebar-text-muted">Source Type</label>
            <select
              className={inputClasses}
              title="Source Type"
              value={sourceType}
              onChange={(e) => {
                setSourceType(e.target.value as SourceType);
                setFile(null);
                setRepoUrl("");
                setStatus("");
              }}
            >
              <option value="documents">Documents (PDF, TXT, MD)</option>
              <option value="videos">Videos</option>
              <option value="emails">Emails</option>
              <option value="source-code">Source Code</option>
            </select>
          </div>

          {/* Source code input mode toggle */}
          {sourceType === "source-code" && (
            <div>
              <label className="mb-1.5 block text-sm font-medium text-sidebar-text-muted">Input Method</label>
              <div className="flex gap-1 rounded-xl border border-input-border bg-main-bg p-1">
                <button
                  type="button"
                  className={`flex-1 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                    codeInputMode === "git"
                      ? "bg-accent text-white"
                      : "text-sidebar-text-muted hover:text-sidebar-text"
                  }`}
                  onClick={() => { setCodeInputMode("git"); setFile(null); setStatus(""); }}
                >
                  Git Repository URL
                </button>
                <button
                  type="button"
                  className={`flex-1 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                    codeInputMode === "zip"
                      ? "bg-accent text-white"
                      : "text-sidebar-text-muted hover:text-sidebar-text"
                  }`}
                  onClick={() => { setCodeInputMode("zip"); setRepoUrl(""); setStatus(""); }}
                >
                  Upload ZIP
                </button>
              </div>
            </div>
          )}

          {/* Git URL input */}
          {isGitMode && (
            <div>
              <label className="mb-1.5 block text-sm font-medium text-sidebar-text-muted">Repository URL</label>
              <input
                className={inputClasses}
                type="url"
                placeholder="https://github.com/org/repo"
                value={repoUrl}
                onChange={(e) => setRepoUrl(e.target.value)}
              />
              <p className="mt-1 text-xs text-sidebar-text-muted">
                Public HTTPS git URL. The repo will be shallow-cloned and indexed.
              </p>
            </div>
          )}

          {/* Repo name (for both code modes) */}
          {sourceType === "source-code" && (
            <div>
              <label className="mb-1.5 block text-sm font-medium text-sidebar-text-muted">
                Repository Name <span className="text-sidebar-text-muted/50">(optional)</span>
              </label>
              <input
                className={inputClasses}
                type="text"
                placeholder="e.g. payment-service"
                value={repoName}
                onChange={(e) => setRepoName(e.target.value)}
              />
              <p className="mt-1 text-xs text-sidebar-text-muted">
                A label for this codebase. Auto-derived from URL if left empty.
              </p>
            </div>
          )}

          {/* File upload (hidden in git mode) */}
          {!isGitMode && (
            <div>
              <label className="mb-1.5 block text-sm font-medium text-sidebar-text-muted">Upload File</label>
              <input
                className="w-full rounded-xl border border-input-border bg-main-bg px-4 py-2 text-sm text-sidebar-text file:mr-4 file:rounded-md file:border-0 file:bg-sidebar-hover file:px-4 file:py-2 file:text-sm file:font-semibold file:text-sidebar-text hover:file:bg-sidebar-border transition-colors outline-none focus:border-sidebar-border focus:ring-1 focus:ring-sidebar-border"
                type="file"
                title="Choose a file to upload"
                accept={ACCEPT_MAP[sourceType]}
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
              <p className="mt-1 text-xs text-sidebar-text-muted">{FILE_HINTS[sourceType]}</p>
            </div>
          )}

          <button
            className="w-full rounded-xl bg-accent px-4 py-3 text-sm font-medium text-white hover:bg-accent-hover transition-colors mt-2 disabled:opacity-50 disabled:cursor-not-allowed"
            type="submit"
            disabled={loading || !canSubmit}
          >
            {loading
              ? isGitMode ? "Cloning & Indexing..." : "Uploading..."
              : isGitMode ? "Clone and Ingest" : "Upload to Knowledge Base"}
          </button>
        </form>
        {status ? (
          <div className="mt-6 rounded-lg bg-sidebar-hover p-4 border border-input-border">
            <p className="text-sm text-sidebar-text">{status}</p>
          </div>
        ) : null}
      </div>
    </div>
  );
}
