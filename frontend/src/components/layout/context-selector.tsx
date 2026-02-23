"use client";

import { useEffect, useState } from "react";

import { apiFetch } from "@/lib/api-client";
import { useTenantContext } from "@/hooks/use-tenant-context";
import type { Project, Tenant } from "@/types";

export function ContextSelector({ isCollapsed = false }: { isCollapsed?: boolean }) {
  const { tenantId, projectId, setTenant, setProject } = useTenantContext();
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);

  useEffect(() => {
    apiFetch<Tenant[]>("/api/tenants")
      .then((data) => {
        setTenants(data);
        if (data.length > 0 && !tenantId) {
          setTenant(data[0].id);
        }
      })
      .catch(() => setTenants([]));
  }, [tenantId, setTenant]);

  useEffect(() => {
    if (!tenantId) {
      setProjects([]);
      return;
    }

    apiFetch<Project[]>(`/api/tenants/${tenantId}/projects`)
      .then((data) => {
        setProjects(data);
        if (data.length > 0 && !projectId) {
          setProject(data[0].id);
        }
      })
      .catch(() => setProjects([]));
  }, [tenantId, projectId, setProject]);

  if (isCollapsed) return null;

  return (
    <div className="flex flex-col gap-2 p-2">
      <div className="text-xs font-semibold text-sidebar-text-muted px-2 uppercase">Workspace</div>
      <select
        className="w-full rounded-md bg-sidebar-hover border-transparent px-2 py-1.5 text-sm text-sidebar-text outline-none focus:ring-1 focus:ring-sidebar-border"
        value={tenantId ?? ""}
        onChange={(e) => setTenant(Number(e.target.value) || null)}
      >
        {tenants.map((tenant) => (
          <option key={tenant.id} value={tenant.id}>
            {tenant.name}
          </option>
        ))}
      </select>

      <select
        className="w-full rounded-md bg-sidebar-hover border-transparent px-2 py-1.5 text-sm text-sidebar-text outline-none focus:ring-1 focus:ring-sidebar-border"
        value={projectId ?? ""}
        onChange={(e) => setProject(Number(e.target.value) || null)}
      >
        {projects.map((project) => (
          <option key={project.id} value={project.id}>
            {project.name}
          </option>
        ))}
      </select>
    </div>
  );
}
