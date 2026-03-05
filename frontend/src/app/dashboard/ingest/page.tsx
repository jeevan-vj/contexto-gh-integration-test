"use client";

import { FormEvent, useCallback, useRef, useState } from "react";
import {
  FileText,
  Video,
  Mail,
  Code2,
  Upload,
  X,
  CheckCircle2,
  AlertCircle,
  GitBranch,
  FileArchive,
  Loader2,
} from "lucide-react";

import { getToken } from "@/lib/auth";
import { useTenantContext } from "@/hooks/use-tenant-context";

const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

type SourceType = "documents" | "videos" | "emails" | "source-code";
type CodeInputMode = "zip" | "git";

const SOURCE_OPTIONS: {
  value: SourceType;
  label: string;
  icon: typeof FileText;
  hint: string;
  accept: string | undefined;
}[] = [
  {
    value: "documents",
    label: "Documents",
    icon: FileText,
    hint: "PDF, TXT, or Markdown files",
    accept: ".pdf,.txt,.md,.markdown",
  },
  {
    value: "videos",
    label: "Videos",
    icon: Video,
    hint: "MP4, WebM, or other video files",
    accept: "video/*",
  },
  {
    value: "emails",
    label: "Emails",
    icon: Mail,
    hint: "EML or MSG email files",
    accept: ".eml,.msg",
  },
  {
    value: "source-code",
    label: "Source Code",
    icon: Code2,
    hint: "ZIP archive or Git repository",
    accept: ".zip",
  },
];

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

type StatusState = {
  type: "success" | "error" | "idle";
  message: string;
};

export default function IngestPage() {
  const { tenantId, projectId } = useTenantContext();
  const [sourceType, setSourceType] = useState<SourceType>("documents");
  const [codeInputMode, setCodeInputMode] = useState<CodeInputMode>("git");
  const [file, setFile] = useState<File | null>(null);
  const [repoName, setRepoName] = useState("");
  const [repoUrl, setRepoUrl] = useState("");
  const [status, setStatus] = useState<StatusState>({ type: "idle", message: "" });
  const [loading, setLoading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const currentSource = SOURCE_OPTIONS.find((s) => s.value === sourceType)!;
  const isGitMode = sourceType === "source-code" && codeInputMode === "git";
  const canSubmit = isGitMode
    ? !!repoUrl.trim() && !!tenantId && !!projectId
    : !!file && !!tenantId && !!projectId;

  const handleDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      setDragOver(false);
      const droppedFile = e.dataTransfer.files[0];
      if (droppedFile) setFile(droppedFile);
    },
    []
  );

  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(true);
  }, []);

  const handleDragLeave = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
  }, []);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!tenantId || !projectId) {
      setStatus({ type: "error", message: "Select a tenant and project first." });
      return;
    }

    setLoading(true);
    setStatus({ type: "idle", message: "" });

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
          setStatus({ type: "error", message: "Select a file first." });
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
        setStatus({ type: "error", message: text });
        return;
      }

      const data = (await response.json()) as { job_id: number; status: string };
      setStatus({
        type: "success",
        message: `Ingestion job #${data.job_id} started — ${data.status}`,
      });
      setFile(null);
      setRepoUrl("");
      setRepoName("");
      if (fileInputRef.current) fileInputRef.current.value = "";
    } catch {
      setStatus({ type: "error", message: "Network error. Please try again." });
    } finally {
      setLoading(false);
    }
  }

  const inputClasses =
    "w-full rounded-xl border border-input-border bg-main-bg px-4 py-2.5 text-sm text-sidebar-text outline-none focus:border-accent focus:ring-1 focus:ring-accent/30 transition-all placeholder:text-sidebar-text-muted/50";

  return (
    <div className="flex h-full flex-col items-center px-4 py-10 overflow-y-auto">
      <div className="w-full max-w-2xl space-y-8">
        {/* Header */}
        <div>
          <h1 className="text-2xl font-bold text-sidebar-text">Ingest Data</h1>
          <p className="mt-1 text-sm text-sidebar-text-muted">
            Add documents, videos, emails, or source code to your project&apos;s knowledge base.
          </p>
        </div>

        <form onSubmit={onSubmit} className="space-y-8">
          {/* Source type cards */}
          <section>
            <label className="mb-3 block text-xs font-semibold uppercase tracking-wider text-sidebar-text-muted">
              Source Type
            </label>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {SOURCE_OPTIONS.map((opt) => {
                const Icon = opt.icon;
                const isActive = sourceType === opt.value;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => {
                      setSourceType(opt.value);
                      setFile(null);
                      setRepoUrl("");
                      setStatus({ type: "idle", message: "" });
                      if (fileInputRef.current) fileInputRef.current.value = "";
                    }}
                    className={`group flex flex-col items-center gap-2 rounded-2xl border-2 px-3 py-4 text-center transition-all ${
                      isActive
                        ? "border-accent bg-accent/10 shadow-[0_0_0_1px_rgba(var(--accent-rgb,59,130,246),0.15)]"
                        : "border-input-border bg-input-bg hover:border-sidebar-border hover:bg-sidebar-hover"
                    }`}
                  >
                    <div
                      className={`flex h-10 w-10 items-center justify-center rounded-xl transition-colors ${
                        isActive
                          ? "bg-accent text-white"
                          : "bg-sidebar-hover text-sidebar-text-muted group-hover:text-sidebar-text"
                      }`}
                    >
                      <Icon size={20} />
                    </div>
                    <span
                      className={`text-xs font-medium transition-colors ${
                        isActive ? "text-accent" : "text-sidebar-text-muted group-hover:text-sidebar-text"
                      }`}
                    >
                      {opt.label}
                    </span>
                  </button>
                );
              })}
            </div>
          </section>

          {/* Source code mode toggle */}
          {sourceType === "source-code" && (
            <section>
              <label className="mb-3 block text-xs font-semibold uppercase tracking-wider text-sidebar-text-muted">
                Input Method
              </label>
              <div className="flex gap-1 rounded-xl border border-input-border bg-main-bg p-1">
                {[
                  { mode: "git" as const, icon: GitBranch, label: "Git Repository" },
                  { mode: "zip" as const, icon: FileArchive, label: "Upload ZIP" },
                ].map(({ mode, icon: MIcon, label }) => (
                  <button
                    key={mode}
                    type="button"
                    className={`flex flex-1 items-center justify-center gap-2 rounded-lg px-3 py-2.5 text-sm font-medium transition-all ${
                      codeInputMode === mode
                        ? "bg-accent text-white shadow-sm"
                        : "text-sidebar-text-muted hover:text-sidebar-text"
                    }`}
                    onClick={() => {
                      setCodeInputMode(mode);
                      setFile(null);
                      setRepoUrl("");
                      setStatus({ type: "idle", message: "" });
                    }}
                  >
                    <MIcon size={16} />
                    {label}
                  </button>
                ))}
              </div>
            </section>
          )}

          {/* Git URL inputs */}
          {isGitMode && (
            <section className="space-y-4">
              <div>
                <label className="mb-1.5 block text-sm font-medium text-sidebar-text-muted">
                  Repository URL
                </label>
                <div className="relative">
                  <GitBranch
                    size={16}
                    className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-sidebar-text-muted"
                  />
                  <input
                    className={`${inputClasses} pl-10`}
                    type="url"
                    placeholder="https://github.com/org/repo"
                    value={repoUrl}
                    onChange={(e) => setRepoUrl(e.target.value)}
                  />
                </div>
                <p className="mt-1.5 text-xs text-sidebar-text-muted/70">
                  Public HTTPS URL. The repo will be shallow-cloned and indexed.
                </p>
              </div>
              <div>
                <label className="mb-1.5 block text-sm font-medium text-sidebar-text-muted">
                  Repository Name{" "}
                  <span className="font-normal text-sidebar-text-muted/50">(optional)</span>
                </label>
                <input
                  className={inputClasses}
                  type="text"
                  placeholder="e.g. payment-service"
                  value={repoName}
                  onChange={(e) => setRepoName(e.target.value)}
                />
                <p className="mt-1.5 text-xs text-sidebar-text-muted/70">
                  A label for this codebase. Auto-derived from URL if left empty.
                </p>
              </div>
            </section>
          )}

          {/* Repo name for ZIP mode */}
          {sourceType === "source-code" && codeInputMode === "zip" && (
            <div>
              <label className="mb-1.5 block text-sm font-medium text-sidebar-text-muted">
                Repository Name{" "}
                <span className="font-normal text-sidebar-text-muted/50">(optional)</span>
              </label>
              <input
                className={inputClasses}
                type="text"
                placeholder="e.g. payment-service"
                value={repoName}
                onChange={(e) => setRepoName(e.target.value)}
              />
            </div>
          )}

          {/* Drag & drop file upload zone */}
          {!isGitMode && (
            <section>
              <label className="mb-3 block text-xs font-semibold uppercase tracking-wider text-sidebar-text-muted">
                Upload File
              </label>
              <div
                onDrop={handleDrop}
                onDragOver={handleDragOver}
                onDragLeave={handleDragLeave}
                onClick={() => fileInputRef.current?.click()}
                className={`relative cursor-pointer rounded-2xl border-2 border-dashed p-8 text-center transition-all ${
                  dragOver
                    ? "border-accent bg-accent/5 scale-[1.01]"
                    : file
                      ? "border-accent/40 bg-accent/5"
                      : "border-input-border bg-main-bg hover:border-sidebar-border hover:bg-sidebar-hover/30"
                }`}
              >
                <input
                  ref={fileInputRef}
                  type="file"
                  className="hidden"
                  aria-label="Upload file"
                  accept={currentSource.accept}
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                />

                {file ? (
                  <div className="flex flex-col items-center gap-3">
                    <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-accent/15">
                      <currentSource.icon size={24} className="text-accent" />
                    </div>
                    <div>
                      <p className="text-sm font-medium text-sidebar-text">{file.name}</p>
                      <p className="mt-0.5 text-xs text-sidebar-text-muted">
                        {formatFileSize(file.size)}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        setFile(null);
                        if (fileInputRef.current) fileInputRef.current.value = "";
                      }}
                      className="flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium text-sidebar-text-muted hover:bg-sidebar-hover hover:text-sidebar-text transition-colors"
                    >
                      <X size={14} />
                      Remove
                    </button>
                  </div>
                ) : (
                  <div className="flex flex-col items-center gap-3">
                    <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-sidebar-hover">
                      <Upload size={24} className="text-sidebar-text-muted" />
                    </div>
                    <div>
                      <p className="text-sm text-sidebar-text">
                        <span className="font-medium text-accent">Click to browse</span> or drag
                        and drop
                      </p>
                      <p className="mt-1 text-xs text-sidebar-text-muted">{currentSource.hint}</p>
                    </div>
                  </div>
                )}
              </div>
            </section>
          )}

          {/* Submit */}
          <button
            type="submit"
            disabled={loading || !canSubmit}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-accent px-4 py-3.5 text-sm font-semibold text-white shadow-sm transition-all hover:bg-accent-hover hover:shadow-md active:scale-[0.98] disabled:pointer-events-none disabled:opacity-40"
          >
            {loading ? (
              <>
                <Loader2 size={18} className="animate-spin" />
                {isGitMode ? "Cloning & Indexing…" : "Uploading…"}
              </>
            ) : (
              <>
                <Upload size={18} />
                {isGitMode ? "Clone & Ingest Repository" : "Upload to Knowledge Base"}
              </>
            )}
          </button>
        </form>

        {/* Status toast */}
        {status.type !== "idle" && (
          <div
            className={`flex items-start gap-3 rounded-xl border p-4 transition-all ${
              status.type === "success"
                ? "border-green-500/20 bg-green-500/10"
                : "border-red-500/20 bg-red-500/10"
            }`}
          >
            {status.type === "success" ? (
              <CheckCircle2 size={18} className="mt-0.5 shrink-0 text-green-400" />
            ) : (
              <AlertCircle size={18} className="mt-0.5 shrink-0 text-red-400" />
            )}
            <p
              className={`flex-1 text-sm ${
                status.type === "success" ? "text-green-300" : "text-red-300"
              }`}
            >
              {status.message}
            </p>
            <button
              type="button"
              aria-label="Dismiss"
              onClick={() => setStatus({ type: "idle", message: "" })}
              className="shrink-0 text-sidebar-text-muted hover:text-sidebar-text transition-colors"
            >
              <X size={16} />
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
