import type { ChatSession } from "@/lib/api-client";

type ScopeMode = "scoped" | "all_authorized";

type SelectedScope = {
  scopeMode: ScopeMode;
  tenantId: number | null;
  projectId: number | null;
};

/** Mirrors the backend chat guard: a scoped session only accepts its own tenant and project. */
export function sessionMatchesScope(
  session: Pick<ChatSession, "scope_mode" | "tenant_id" | "project_id">,
  selected: SelectedScope
): boolean {
  const sessionMode: ScopeMode = session.scope_mode ?? "scoped";
  if (sessionMode !== selected.scopeMode) return false;
  switch (sessionMode) {
    case "all_authorized":
      return true;
    case "scoped":
      if (session.tenant_id !== selected.tenantId) return false;
      return session.project_id == null || selected.projectId == null || session.project_id === selected.projectId;
    default: {
      const unhandled: never = sessionMode;
      return unhandled;
    }
  }
}
