import { afterEach, beforeEach, describe, expect, it } from "vitest";

function memoryStorage() {
  const store = new Map<string, string>();
  return {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => {
      store.set(key, value);
    },
    removeItem: (key: string) => {
      store.delete(key);
    },
    clear: () => {
      store.clear();
    },
  };
}

describe("auth session", () => {
  const previousWindow = (globalThis as { window?: unknown }).window;
  const previousLocal = (globalThis as { localStorage?: unknown }).localStorage;
  const previousSession = (globalThis as { sessionStorage?: unknown }).sessionStorage;

  beforeEach(() => {
    const localStorage = memoryStorage();
    const sessionStorage = memoryStorage();
    Object.defineProperty(globalThis, "localStorage", { configurable: true, value: localStorage });
    Object.defineProperty(globalThis, "sessionStorage", { configurable: true, value: sessionStorage });
    Object.defineProperty(globalThis, "window", {
      configurable: true,
      value: { localStorage, sessionStorage },
    });
  });

  afterEach(() => {
    Object.defineProperty(globalThis, "window", { configurable: true, value: previousWindow });
    Object.defineProperty(globalThis, "localStorage", { configurable: true, value: previousLocal });
    Object.defineProperty(globalThis, "sessionStorage", { configurable: true, value: previousSession });
  });

  it("signOut clears the JWT and leftover workspace scope", async () => {
    const { setToken, signOut, getToken } = await import("@/lib/auth");
    setToken("jwt-for-other-user");
    window.sessionStorage.setItem("contexto.tenantId", "3");
    window.sessionStorage.setItem("contexto.projectId", "1");
    window.sessionStorage.setItem("contexto.scopeMode", "scoped");

    signOut();

    expect(getToken()).toBe("");
    expect(window.sessionStorage.getItem("contexto.tenantId")).toBeNull();
    expect(window.sessionStorage.getItem("contexto.projectId")).toBeNull();
    expect(window.sessionStorage.getItem("contexto.scopeMode")).toBeNull();
  });

  it("setToken replaces the JWT and clears prior workspace scope so a new login cannot inherit another user's tenant", async () => {
    const { setToken, getToken } = await import("@/lib/auth");
    window.sessionStorage.setItem("contexto.tenantId", "3");
    window.sessionStorage.setItem("contexto.projectId", "15");

    setToken("jwt-jordan");

    expect(getToken()).toBe("jwt-jordan");
    expect(window.sessionStorage.getItem("contexto.tenantId")).toBeNull();
    expect(window.sessionStorage.getItem("contexto.projectId")).toBeNull();
  });

  it("signOut clears the session cookie that middleware uses", async () => {
    const writes: string[] = [];
    Object.defineProperty(globalThis, "document", {
      configurable: true,
      value: {
        set cookie(value: string) {
          writes.push(value);
        },
        get cookie() {
          return writes.join("; ");
        },
      },
    });
    const { setToken, signOut } = await import("@/lib/auth");
    setToken("jwt-jordan");
    signOut();

    expect(writes.some((value) => value.startsWith("contexto_session=1"))).toBe(true);
    expect(writes.some((value) => value.includes("contexto_session=") && value.includes("Max-Age=0"))).toBe(
      true
    );
  });
});
