"use client";

import { createContext, useContext, useEffect, type ReactNode } from "react";

import {
  useDashboardBootstrap,
  type DashboardBootstrap,
} from "@/hooks/use-dashboard-bootstrap";
import { useTenantContext } from "@/hooks/use-tenant-context";

const DashboardBootstrapContext = createContext<DashboardBootstrap | null>(null);

export function DashboardBootstrapProvider({ children }: { children: ReactNode }) {
  const hydrateFromStorage = useTenantContext((state) => state.hydrateFromStorage);
  const bootstrap = useDashboardBootstrap();

  useEffect(() => {
    hydrateFromStorage();
  }, [hydrateFromStorage]);

  return (
    <DashboardBootstrapContext.Provider value={bootstrap}>
      {children}
    </DashboardBootstrapContext.Provider>
  );
}

export function useDashboardBootstrapContext(): DashboardBootstrap {
  const context = useContext(DashboardBootstrapContext);
  if (!context) {
    throw new Error("useDashboardBootstrapContext must be used within DashboardBootstrapProvider");
  }
  return context;
}
