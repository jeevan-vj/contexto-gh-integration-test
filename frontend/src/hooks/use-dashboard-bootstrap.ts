"use client";

import { useCallback, useEffect, useState } from "react";

import { useTenantContext } from "@/hooks/use-tenant-context";
import { fetchLLMModels, apiFetch } from "@/lib/api-client";
import {
  getBootstrapCached,
  invalidateBootstrapCache,
} from "@/lib/bootstrap-cache";
import type { ModelOption, Project, Tenant } from "@/types";

const TENANTS_KEY = "dashboard:tenants";
const MODELS_KEY = "dashboard:models";
const projectsKey = (tenantId: number) => `dashboard:projects:${tenantId}`;

export type DashboardBootstrap = {
  tenants: Tenant[];
  projects: Project[];
  models: ModelOption[];
  isLoading: boolean;
  reload: () => Promise<void>;
};

export function useDashboardBootstrap(): DashboardBootstrap {
  const { tenantId, scopeMode } = useTenantContext();
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [models, setModels] = useState<ModelOption[]>([]);
  const [isLoading, setIsLoading] = useState(true);

  const load = useCallback(
    async (force = false) => {
      if (force) {
        invalidateBootstrapCache(TENANTS_KEY);
        invalidateBootstrapCache(MODELS_KEY);
        if (tenantId) invalidateBootstrapCache(projectsKey(tenantId));
      }

      setIsLoading(true);
      try {
        const [nextTenants, nextModels] = await Promise.all([
          getBootstrapCached(TENANTS_KEY, () => apiFetch<Tenant[]>("/api/tenants")),
          getBootstrapCached(MODELS_KEY, fetchLLMModels),
        ]);
        setTenants(nextTenants);
        setModels(nextModels);

        if (!tenantId || scopeMode === "all_authorized") {
          setProjects([]);
          return;
        }

        const nextProjects = await getBootstrapCached(
          projectsKey(tenantId),
          () => apiFetch<Project[]>(`/api/tenants/${tenantId}/projects`)
        );
        setProjects(nextProjects);
      } catch {
        setTenants([]);
        setModels([]);
        setProjects([]);
      } finally {
        setIsLoading(false);
      }
    },
    [scopeMode, tenantId]
  );

  useEffect(() => {
    void load();
  }, [load]);

  const reload = useCallback(() => load(true), [load]);

  return { tenants, projects, models, isLoading, reload };
}
