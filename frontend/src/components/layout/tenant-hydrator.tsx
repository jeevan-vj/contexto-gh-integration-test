"use client";

import { useEffect } from "react";

import { useTenantContext } from "@/hooks/use-tenant-context";

/** Restores tenant/project/scope from sessionStorage after mount (SSR-safe). */
export function TenantHydrator() {
  const hydrateFromStorage = useTenantContext((state) => state.hydrateFromStorage);

  useEffect(() => {
    hydrateFromStorage();
  }, [hydrateFromStorage]);

  return null;
}
