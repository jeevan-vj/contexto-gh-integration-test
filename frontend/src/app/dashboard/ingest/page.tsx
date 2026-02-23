"use client";

import { FormEvent, useState } from "react";

import { getToken } from "@/lib/auth";
import { useTenantContext } from "@/hooks/use-tenant-context";

const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

type SourceType = "documents" | "videos" | "emails";

export default function IngestPage() {
  const { tenantId, projectId } = useTenantContext();
  const [sourceType, setSourceType] = useState<SourceType>("documents");
  const [file, setFile] = useState<File | null>(null);
  const [status, setStatus] = useState("");

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!file || !tenantId || !projectId) {
      setStatus("Select tenant, project, and file first");
      return;
    }

    const formData = new FormData();
    formData.append("tenant_id", String(tenantId));
    formData.append("project_id", String(projectId));
    formData.append("file", file);

    const response = await fetch(`${apiBase}/api/ingest/${sourceType}`, {
      method: "POST",
      headers: { Authorization: `Bearer ${getToken()}` },
      body: formData,
    });

    if (!response.ok) {
      const text = await response.text();
      setStatus(`Failed: ${text}`);
      return;
    }

    const data = (await response.json()) as { job_id: number; status: string };
    setStatus(`Job #${data.job_id}: ${data.status}`);
  }

  return (
    <div className="flex h-full flex-col p-4 pt-10">
      <div className="mx-auto w-full max-w-xl rounded-2xl border border-input-border bg-input-bg p-6 shadow-sm">
        <h2 className="mb-6 text-xl font-semibold text-sidebar-text">Ingest Data</h2>
        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label className="mb-1.5 block text-sm font-medium text-sidebar-text-muted">Source Type</label>
            <select 
              className="w-full rounded-xl border border-input-border bg-main-bg px-4 py-2.5 text-sm text-sidebar-text outline-none focus:border-sidebar-border focus:ring-1 focus:ring-sidebar-border transition-colors" 
              value={sourceType} 
              onChange={(e) => setSourceType(e.target.value as SourceType)}
            >
              <option value="documents">Documents (PDF, TXT, MD)</option>
              <option value="videos">Videos</option>
              <option value="emails">Emails</option>
            </select>
          </div>
          <div>
            <label className="mb-1.5 block text-sm font-medium text-sidebar-text-muted">Upload File</label>
            <input 
              className="w-full rounded-xl border border-input-border bg-main-bg px-4 py-2 text-sm text-sidebar-text file:mr-4 file:rounded-md file:border-0 file:bg-sidebar-hover file:px-4 file:py-2 file:text-sm file:font-semibold file:text-sidebar-text hover:file:bg-sidebar-border transition-colors outline-none focus:border-sidebar-border focus:ring-1 focus:ring-sidebar-border" 
              type="file" 
              onChange={(e) => setFile(e.target.files?.[0] ?? null)} 
            />
          </div>
          <button 
            className="w-full rounded-xl bg-accent px-4 py-3 text-sm font-medium text-white hover:bg-accent-hover transition-colors mt-2 disabled:opacity-50 disabled:cursor-not-allowed" 
            type="submit"
          >
            Upload to Knowledge Base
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
