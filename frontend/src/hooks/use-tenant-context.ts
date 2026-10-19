"use client";

import { create } from "zustand";

export type ChatScopeMode = "scoped" | "all_authorized";

const STORAGE_KEYS = {
  tenantId: "contexto.tenantId",
  projectId: "contexto.projectId",
  scopeMode: "contexto.scopeMode",
} as const;

const DEFAULT_STATE = {
  tenantId: null as number | null,
  projectId: null as number | null,
  scopeMode: "scoped" as ChatScopeMode,
};

function readStoredId(key: string): number | null {
  if (typeof window === "undefined") return null;
  const value = Number(window.sessionStorage.getItem(key));
  return Number.isInteger(value) && value > 0 ? value : null;
}

function readStoredState(): typeof DEFAULT_STATE {
  if (typeof window === "undefined") return DEFAULT_STATE;
  return {
    tenantId: readStoredId(STORAGE_KEYS.tenantId),
    projectId: readStoredId(STORAGE_KEYS.projectId),
    scopeMode:
      window.sessionStorage.getItem(STORAGE_KEYS.scopeMode) === "all_authorized"
        ? "all_authorized"
        : "scoped",
  };
}

function persistState(state: typeof DEFAULT_STATE): void {
  if (typeof window === "undefined") return;
  const storage = window.sessionStorage;
  if (state.tenantId === null) storage.removeItem(STORAGE_KEYS.tenantId);
  else storage.setItem(STORAGE_KEYS.tenantId, String(state.tenantId));
  if (state.projectId === null) storage.removeItem(STORAGE_KEYS.projectId);
  else storage.setItem(STORAGE_KEYS.projectId, String(state.projectId));
  storage.setItem(STORAGE_KEYS.scopeMode, state.scopeMode);
}

type TenantState = typeof DEFAULT_STATE & {
  hydrated: boolean;
  hydrateFromStorage: () => void;
  reset: () => void;
  setTenant: (tenantId: number | null) => void;
  setProject: (projectId: number | null) => void;
  setScopeMode: (scopeMode: ChatScopeMode) => void;
};

/**
 * Always initialize with SSR-safe defaults. Reading sessionStorage during store
 * creation causes hydration mismatches (server null vs client restored ids).
 */
export const useTenantContext = create<TenantState>((set, get) => ({
  ...DEFAULT_STATE,
  hydrated: false,
  hydrateFromStorage: () => {
    if (get().hydrated) return;
    const stored = readStoredState();
    persistState(stored);
    set({ ...stored, hydrated: true });
  },
  reset: () => {
    persistState(DEFAULT_STATE);
    set({ ...DEFAULT_STATE, hydrated: true });
  },
  setTenant: (tenantId) => {
    const next = { tenantId, projectId: null, scopeMode: "scoped" as const };
    persistState(next);
    set({ ...next, hydrated: true });
  },
  setProject: (projectId) => {
    const current = get();
    const next = {
      tenantId: current.tenantId,
      projectId,
      scopeMode: current.scopeMode,
    };
    persistState(next);
    set({ projectId, hydrated: true });
  },
  setScopeMode: (scopeMode) =>
    set((state) => {
      const next = {
        tenantId: state.tenantId,
        scopeMode,
        projectId: scopeMode === "all_authorized" ? null : state.projectId,
      };
      persistState(next);
      return { ...next, hydrated: true };
    }),
}));
