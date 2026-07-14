"use client";

import { useEffect, useState } from "react";

import { apiFetch, updateProjectPersona } from "@/lib/api-client";
import { useTenantContext } from "@/hooks/use-tenant-context";
import type { Project } from "@/types";

export function PersonaSettings() {
  const { tenantId, projectId } = useTenantContext();
  const [persona, setPersona] = useState("");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!tenantId || !projectId) {
      setPersona("");
      return;
    }

    let cancelled = false;
    apiFetch<Project[]>(`/api/tenants/${tenantId}/projects`)
      .then((projects) => {
        if (cancelled) return;
        const project = projects.find((p) => p.id === projectId);
        setPersona(project?.persona_prompt ?? "");
      })
      .catch(() => {
        if (!cancelled) setPersona("");
      });

    return () => {
      cancelled = true;
    };
  }, [tenantId, projectId]);

  if (!tenantId || !projectId) {
    return null;
  }

  const handleSave = async () => {
    setSaving(true);
    setMessage(null);
    try {
      await updateProjectPersona(tenantId, projectId, persona);
      setMessage("Persona saved.");
    } catch {
      setMessage("Failed to save persona.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="border-b border-white/10 px-4 py-2 text-sm">
      <label htmlFor="persona-prompt" className="mb-1 block font-medium text-sidebar-text">
        Assistant persona (project)
      </label>
      <textarea
        id="persona-prompt"
        rows={2}
        className="w-full resize-y rounded-md border border-white/10 bg-main-bg/50 px-2 py-1 text-xs text-main-text"
        placeholder="e.g. You are ShopMax L2 support. Be concise and cite KB articles."
        value={persona}
        onChange={(e) => setPersona(e.target.value)}
      />
      <div className="mt-1 flex items-center gap-2">
        <button
          type="button"
          onClick={() => void handleSave()}
          disabled={saving}
          className="rounded bg-white/10 px-2 py-0.5 text-xs hover:bg-white/20 disabled:opacity-50"
        >
          {saving ? "Saving…" : "Save persona"}
        </button>
        {message ? <span className="text-xs text-sidebar-text/80">{message}</span> : null}
      </div>
    </div>
  );
}
