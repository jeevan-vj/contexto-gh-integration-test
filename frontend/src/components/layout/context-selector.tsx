"use client";

import { useEffect, useState } from "react";

import { apiFetch } from "@/lib/api-client";
import { useTenantContext } from "@/hooks/use-tenant-context";
import type { Project, Tenant } from "@/types";

export function ContextSelector({ isCollapsed = false }: { isCollapsed?: boolean }) {
  const { tenantId, projectId, scopeMode, setTenant, setProject, setScopeMode } = useTenantContext();
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [isCreatingWorkspace, setIsCreatingWorkspace] = useState(false);
  const [isCreatingProject, setIsCreatingProject] = useState(false);
  const [newWorkspaceName, setNewWorkspaceName] = useState("");
  const [newProjectName, setNewProjectName] = useState("");
  const [error, setError] = useState<string | null>(null);

  const isGeneric = scopeMode === "all_authorized";

  const fetchTenants = () => {
    apiFetch<Tenant[]>("/api/tenants")
      .then((data) => {
        setTenants(data);
        if (data.length > 0 && !tenantId && !isGeneric) {
          setTenant(data[0].id);
        }
      })
      .catch(() => setTenants([]));
  };

  const fetchProjects = () => {
    if (!tenantId || isGeneric) {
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
  };

  useEffect(() => {
    fetchTenants();
  }, []);

  useEffect(() => {
    fetchProjects();
  }, [tenantId, isGeneric]);

  const handleCreateWorkspace = async () => {
    if (!newWorkspaceName.trim()) return;
    setError(null);

    try {
      const tenant = await apiFetch<Tenant>("/api/tenants", {
        method: "POST",
        body: JSON.stringify({ name: newWorkspaceName.trim() }),
      });
      setTenants((prev) => [...prev, tenant]);
      setTenant(tenant.id);
      setNewWorkspaceName("");
      setIsCreatingWorkspace(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create workspace");
    }
  };

  const handleCreateProject = async () => {
    if (!newProjectName.trim() || !tenantId) return;
    setError(null);

    try {
      const project = await apiFetch<Project>(`/api/tenants/${tenantId}/projects`, {
        method: "POST",
        body: JSON.stringify({ name: newProjectName.trim() }),
      });
      setProjects((prev) => [...prev, project]);
      setProject(project.id);
      setNewProjectName("");
      setIsCreatingProject(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create project");
    }
  };

  if (isCollapsed) return null;

  return (
    <div className="flex flex-col gap-3 p-2">
      {error && (
        <div className="text-xs text-red-400 px-2 py-1 bg-red-900/20 rounded">
          {error}
        </div>
      )}

      <div>
        <div className="flex items-center justify-between px-2 mb-1">
          <span className="text-xs font-semibold text-sidebar-text-muted uppercase">Chat scope</span>
        </div>
        <select
          aria-label="Select chat scope"
          className="w-full rounded-md bg-sidebar-hover border-transparent px-2 py-1.5 text-sm text-sidebar-text outline-none focus:ring-1 focus:ring-sidebar-border"
          value={scopeMode}
          onChange={(e) => {
            const next = e.target.value === "all_authorized" ? "all_authorized" : "scoped";
            setScopeMode(next);
            if (next === "scoped" && !tenantId && tenants[0]) {
              setTenant(tenants[0].id);
            }
          }}
        >
          <option value="scoped">This workspace / project</option>
          <option value="all_authorized">All authorized workspaces</option>
        </select>
        {isGeneric && (
          <p className="mt-1 px-2 text-[11px] text-sidebar-text-muted">
            Searching every workspace you can access. Attachments disabled.
          </p>
        )}
      </div>

      {!isGeneric && (
        <>
          <div>
            <div className="flex items-center justify-between px-2 mb-1">
              <span className="text-xs font-semibold text-sidebar-text-muted uppercase">Workspace</span>
              <button
                onClick={() => setIsCreatingWorkspace(!isCreatingWorkspace)}
                className="text-sidebar-text-muted hover:text-sidebar-text text-lg leading-none"
                title="Create workspace"
              >
                +
              </button>
            </div>

            {isCreatingWorkspace ? (
              <div className="flex gap-1">
                <input
                  type="text"
                  value={newWorkspaceName}
                  onChange={(e) => setNewWorkspaceName(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && handleCreateWorkspace()}
                  placeholder="Workspace name"
                  className="flex-1 rounded-md bg-sidebar-hover border border-sidebar-border px-2 py-1.5 text-sm text-sidebar-text outline-none focus:ring-1 focus:ring-sidebar-border"
                  autoFocus
                />
                <button
                  onClick={handleCreateWorkspace}
                  className="px-2 py-1.5 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-md"
                >
                  Add
                </button>
                <button
                  onClick={() => {
                    setIsCreatingWorkspace(false);
                    setNewWorkspaceName("");
                    setError(null);
                  }}
                  className="px-2 py-1.5 text-sm text-sidebar-text-muted hover:text-sidebar-text"
                >
                  ×
                </button>
              </div>
            ) : (
              <select
                aria-label="Select workspace"
                className="w-full rounded-md bg-sidebar-hover border-transparent px-2 py-1.5 text-sm text-sidebar-text outline-none focus:ring-1 focus:ring-sidebar-border"
                value={tenantId ?? ""}
                onChange={(e) => setTenant(Number(e.target.value) || null)}
              >
                {tenants.length === 0 && <option value="">No workspaces</option>}
                {tenants.map((tenant) => (
                  <option key={tenant.id} value={tenant.id}>
                    {tenant.name}
                  </option>
                ))}
              </select>
            )}
          </div>

          <div>
            <div className="flex items-center justify-between px-2 mb-1">
              <span className="text-xs font-semibold text-sidebar-text-muted uppercase">Project</span>
              <button
                onClick={() => setIsCreatingProject(!isCreatingProject)}
                className="text-sidebar-text-muted hover:text-sidebar-text text-lg leading-none disabled:opacity-50"
                title="Create project"
                disabled={!tenantId}
              >
                +
              </button>
            </div>

            {isCreatingProject ? (
              <div className="flex gap-1">
                <input
                  type="text"
                  value={newProjectName}
                  onChange={(e) => setNewProjectName(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && handleCreateProject()}
                  placeholder="Project name"
                  className="flex-1 rounded-md bg-sidebar-hover border border-sidebar-border px-2 py-1.5 text-sm text-sidebar-text outline-none focus:ring-1 focus:ring-sidebar-border"
                  autoFocus
                />
                <button
                  onClick={handleCreateProject}
                  className="px-2 py-1.5 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-md"
                >
                  Add
                </button>
                <button
                  onClick={() => {
                    setIsCreatingProject(false);
                    setNewProjectName("");
                    setError(null);
                  }}
                  className="px-2 py-1.5 text-sm text-sidebar-text-muted hover:text-sidebar-text"
                >
                  ×
                </button>
              </div>
            ) : (
              <select
                aria-label="Select project"
                className="w-full rounded-md bg-sidebar-hover border-transparent px-2 py-1.5 text-sm text-sidebar-text outline-none focus:ring-1 focus:ring-sidebar-border"
                value={projectId ?? ""}
                onChange={(e) => setProject(Number(e.target.value) || null)}
                disabled={!tenantId}
              >
                {projects.length === 0 && <option value="">No projects</option>}
                {projects.map((project) => (
                  <option key={project.id} value={project.id}>
                    {project.name}
                  </option>
                ))}
              </select>
            )}
          </div>
        </>
      )}
    </div>
  );
}
