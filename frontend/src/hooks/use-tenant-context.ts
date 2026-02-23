"use client";

import { create } from "zustand";

type TenantState = {
  tenantId: number | null;
  projectId: number | null;
  setTenant: (tenantId: number | null) => void;
  setProject: (projectId: number | null) => void;
};

export const useTenantContext = create<TenantState>((set) => ({
  tenantId: null,
  projectId: null,
  setTenant: (tenantId) => set({ tenantId, projectId: null }),
  setProject: (projectId) => set({ projectId }),
}));
