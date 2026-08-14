"use client";

import { create } from "zustand";

export type ChatScopeMode = "scoped" | "all_authorized";

type TenantState = {
  tenantId: number | null;
  projectId: number | null;
  scopeMode: ChatScopeMode;
  setTenant: (tenantId: number | null) => void;
  setProject: (projectId: number | null) => void;
  setScopeMode: (scopeMode: ChatScopeMode) => void;
};

export const useTenantContext = create<TenantState>((set) => ({
  tenantId: null,
  projectId: null,
  scopeMode: "scoped",
  setTenant: (tenantId) => set({ tenantId, projectId: null, scopeMode: "scoped" }),
  setProject: (projectId) => set({ projectId }),
  setScopeMode: (scopeMode) =>
    set((state) => ({
      scopeMode,
      // Keep last tenant/project for return to scoped mode, but clear project when entering generic.
      projectId: scopeMode === "all_authorized" ? null : state.projectId,
    })),
}));
