"use client";

import { useEffect, useState } from "react";
import { FileText, Video, Mail, ExternalLink, RefreshCw, HardDrive, Cloud, Database } from "lucide-react";

import { getToken } from "@/lib/auth";
import { useTenantContext } from "@/hooks/use-tenant-context";
import type { IngestionJob } from "@/types";

const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

function getSourceIcon(sourceType: string) {
  switch (sourceType) {
    case "video":
      return <Video size={16} className="text-blue-400" />;
    case "email":
      return <Mail size={16} className="text-green-400" />;
    default:
      return <FileText size={16} className="text-amber-400" />;
  }
}

function getStatusBadge(status: string) {
  const baseClasses = "px-2 py-0.5 rounded-full text-xs font-medium";
  switch (status) {
    case "completed":
      return <span className={`${baseClasses} bg-green-500/20 text-green-400`}>Completed</span>;
    case "running":
      return <span className={`${baseClasses} bg-blue-500/20 text-blue-400`}>Running</span>;
    case "failed":
      return <span className={`${baseClasses} bg-red-500/20 text-red-400`}>Failed</span>;
    default:
      return <span className={`${baseClasses} bg-gray-500/20 text-gray-400`}>{status}</span>;
  }
}

function getStorageBadge(provider: string | null | undefined) {
  const baseClasses = "inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium";
  const storageType = provider?.toLowerCase() || "local";
  
  switch (storageType) {
    case "s3":
      return (
        <span className={`${baseClasses} bg-orange-500/20 text-orange-400`}>
          <Cloud size={10} />
          S3
        </span>
      );
    case "azure":
      return (
        <span className={`${baseClasses} bg-blue-500/20 text-blue-400`}>
          <Cloud size={10} />
          Azure
        </span>
      );
    case "sharepoint":
      return (
        <span className={`${baseClasses} bg-purple-500/20 text-purple-400`}>
          <Database size={10} />
          SharePoint
        </span>
      );
    default:
      return (
        <span className={`${baseClasses} bg-gray-500/20 text-gray-400`}>
          <HardDrive size={10} />
          Local
        </span>
      );
  }
}

function formatDate(dateString: string) {
  const date = new Date(dateString);
  return date.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function DocumentsPage() {
  const { tenantId, projectId } = useTenantContext();
  const [documents, setDocuments] = useState<IngestionJob[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function fetchDocuments() {
    if (!tenantId || !projectId) return;

    setLoading(true);
    setError("");

    try {
      const response = await fetch(
        `${apiBase}/api/ingest/jobs?tenant_id=${tenantId}&project_id=${projectId}`,
        {
          headers: { Authorization: `Bearer ${getToken()}` },
        }
      );

      if (!response.ok) {
        throw new Error("Failed to fetch documents");
      }

      const data = (await response.json()) as IngestionJob[];
      setDocuments(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "An error occurred");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    fetchDocuments();
  }, [tenantId, projectId]);

  if (!tenantId || !projectId) {
    return (
      <div className="flex h-full flex-col items-center justify-center p-4">
        <div className="text-center">
          <FileText size={48} className="mx-auto mb-4 text-sidebar-text-muted" />
          <h2 className="text-xl font-semibold text-sidebar-text mb-2">No Project Selected</h2>
          <p className="text-sm text-sidebar-text-muted">
            Please select a tenant and project from the sidebar to view documents.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col p-4 pt-10">
      <div className="mx-auto w-full max-w-4xl">
        <div className="mb-6 flex items-center justify-between">
          <h2 className="text-xl font-semibold text-sidebar-text">Project Documents</h2>
          <button
            onClick={fetchDocuments}
            disabled={loading}
            className="flex items-center gap-2 rounded-lg border border-input-border bg-input-bg px-3 py-2 text-sm text-sidebar-text hover:bg-sidebar-hover transition-colors disabled:opacity-50"
          >
            <RefreshCw size={16} className={loading ? "animate-spin" : ""} />
            Refresh
          </button>
        </div>

        {error && (
          <div className="mb-4 rounded-lg bg-red-500/10 border border-red-500/20 p-4">
            <p className="text-sm text-red-400">{error}</p>
          </div>
        )}

        {loading && documents.length === 0 ? (
          <div className="flex items-center justify-center py-12">
            <RefreshCw size={24} className="animate-spin text-sidebar-text-muted" />
          </div>
        ) : documents.length === 0 ? (
          <div className="rounded-2xl border border-input-border bg-input-bg p-8 text-center">
            <FileText size={48} className="mx-auto mb-4 text-sidebar-text-muted" />
            <h3 className="text-lg font-medium text-sidebar-text mb-2">No Documents Yet</h3>
            <p className="text-sm text-sidebar-text-muted">
              Upload documents via the Ingestion page to see them here.
            </p>
          </div>
        ) : (
          <div className="rounded-2xl border border-input-border bg-input-bg overflow-hidden">
            <table className="w-full">
              <thead>
                <tr className="border-b border-input-border bg-sidebar-hover/50">
                  <th className="px-4 py-3 text-left text-xs font-semibold uppercase text-sidebar-text-muted">
                    Name
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-semibold uppercase text-sidebar-text-muted">
                    Type
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-semibold uppercase text-sidebar-text-muted">
                    Source
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-semibold uppercase text-sidebar-text-muted">
                    Status
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-semibold uppercase text-sidebar-text-muted">
                    Date
                  </th>
                  <th className="px-4 py-3 text-right text-xs font-semibold uppercase text-sidebar-text-muted">
                    Actions
                  </th>
                </tr>
              </thead>
              <tbody>
                {documents.map((doc) => (
                  <tr
                    key={doc.id}
                    className="border-b border-input-border last:border-b-0 hover:bg-sidebar-hover/30 transition-colors"
                  >
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        {getSourceIcon(doc.source_type)}
                        <span className="text-sm text-sidebar-text truncate max-w-[200px]">
                          {doc.source_name}
                        </span>
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <span className="text-sm text-sidebar-text-muted capitalize">
                        {doc.source_type}
                      </span>
                    </td>
                    <td className="px-4 py-3">{getStorageBadge(doc.storage_provider)}</td>
                    <td className="px-4 py-3">{getStatusBadge(doc.status)}</td>
                    <td className="px-4 py-3">
                      <span className="text-sm text-sidebar-text-muted">
                        {formatDate(doc.created_at)}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      {doc.source_url && doc.status === "completed" ? (
                        <a
                          href={`${apiBase}${doc.source_url}`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 rounded-lg border border-input-border bg-main-bg px-3 py-1.5 text-xs font-medium text-sidebar-text hover:bg-sidebar-hover transition-colors"
                        >
                          <ExternalLink size={12} />
                          View
                        </a>
                      ) : (
                        <span className="text-xs text-sidebar-text-muted">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
