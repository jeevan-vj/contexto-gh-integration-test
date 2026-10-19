import { beforeEach, describe, expect, it } from "vitest";

import { useTenantContext } from "@/hooks/use-tenant-context";

describe("useTenantContext", () => {
  beforeEach(() => {
    useTenantContext.setState({
      tenantId: null,
      projectId: null,
      scopeMode: "scoped",
      hydrated: false,
    });
  });

  it("starts with SSR-safe defaults (no sessionStorage read at init)", () => {
    const state = useTenantContext.getState();
    expect(state.tenantId).toBeNull();
    expect(state.projectId).toBeNull();
    expect(state.scopeMode).toBe("scoped");
    expect(state.hydrated).toBe(false);
  });

  it("hydrateFromStorage is idempotent after first call", () => {
    const storage = new Map<string, string>();
    const sessionStorageMock = {
      getItem: (key: string) => storage.get(key) ?? null,
      setItem: (key: string, value: string) => {
        storage.set(key, value);
      },
      removeItem: (key: string) => {
        storage.delete(key);
      },
    };
    const previousWindow = (globalThis as { window?: unknown }).window;
    Object.defineProperty(globalThis, "window", {
      configurable: true,
      value: { sessionStorage: sessionStorageMock },
    });
    storage.set("contexto.tenantId", "7");
    storage.set("contexto.projectId", "3");

    useTenantContext.getState().hydrateFromStorage();
    expect(useTenantContext.getState().tenantId).toBe(7);
    expect(useTenantContext.getState().projectId).toBe(3);
    expect(useTenantContext.getState().hydrated).toBe(true);

    storage.set("contexto.tenantId", "99");
    useTenantContext.getState().hydrateFromStorage();
    expect(useTenantContext.getState().tenantId).toBe(7);

    Object.defineProperty(globalThis, "window", {
      configurable: true,
      value: previousWindow,
    });
  });

  it("reset clears tenant/project so sign-out cannot keep the previous user's workspace", () => {
    useTenantContext.setState({
      tenantId: 13,
      projectId: 16,
      scopeMode: "all_authorized",
      hydrated: true,
    });

    useTenantContext.getState().reset();

    const state = useTenantContext.getState();
    expect(state.tenantId).toBeNull();
    expect(state.projectId).toBeNull();
    expect(state.scopeMode).toBe("scoped");
    expect(state.hydrated).toBe(true);
  });
});
