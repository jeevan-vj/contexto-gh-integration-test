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
    <div className="max-w-xl rounded border border-slate-200 bg-white p-4">
      <h2 className="mb-4 text-lg font-semibold">Ingest Data</h2>
      <form onSubmit={onSubmit} className="space-y-3">
        <select className="w-full rounded border border-slate-300 px-3 py-2 text-sm" value={sourceType} onChange={(e) => setSourceType(e.target.value as SourceType)}>
          <option value="documents">Documents</option>
          <option value="videos">Videos</option>
          <option value="emails">Emails</option>
        </select>
        <input className="w-full rounded border border-slate-300 px-3 py-2 text-sm" type="file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        <button className="rounded bg-slate-900 px-4 py-2 text-sm text-white" type="submit">Upload</button>
      </form>
      {status ? <p className="mt-3 text-sm text-slate-700">{status}</p> : null}
    </div>
  );
}
