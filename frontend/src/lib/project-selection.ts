import type { Project } from "@/types";

/**
 * Project the selector should switch to, or null to leave the selection alone.
 * The bootstrap project list can still belong to the previous tenant right after a workspace switch.
 */
export function projectToSelect(
  projects: Pick<Project, "id" | "tenant_id">[],
  tenantId: number | null,
  projectId: number | null
): number | null {
  if (tenantId === null) return null;
  const tenantProjects = projects.filter((project) => project.tenant_id === tenantId);
  if (tenantProjects.length === 0) return null;
  if (projectId !== null && tenantProjects.some((project) => project.id === projectId)) return null;
  return tenantProjects[0].id;
}
