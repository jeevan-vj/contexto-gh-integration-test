import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiFetch, apiFetchNoContent, resetUnauthorizedHandler, setUnauthorizedHandler } from "@/lib/api-client";
import { getToken, setToken } from "@/lib/auth";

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

function jsonResponse(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("apiFetch auth errors", () => {
  beforeEach(() => {
    Object.defineProperty(globalThis, "localStorage", {
      configurable: true,
      value: memoryStorage(),
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    resetUnauthorizedHandler();
    localStorage.clear();
  });

  it("returns parsed JSON on success", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(200, { ok: true }));

    await expect(apiFetch<{ ok: boolean }>("/api/sessions")).resolves.toEqual({ ok: true });
  });

  it("throws ApiError with the backend detail and clears the session on 401", async () => {
    setToken("expired-jwt");
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse(401, { detail: "Invalid credentials" })
    );

    const error = await apiFetch("/api/sessions").catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 401, detail: "Invalid credentials" });
    expect(onUnauthorized).toHaveBeenCalledOnce();
    expect(getToken()).toBe("");
  });

  it("does not clear the session on 403 and still throws a typed error", async () => {
    setToken("member-jwt");
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse(403, { detail: "Curator role required" })
    );

    const error = await apiFetch("/api/ingest/documents").catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 403, detail: "Curator role required" });
    expect(onUnauthorized).not.toHaveBeenCalled();
    expect(getToken()).toBe("member-jwt");
  });

  it("drops HTML error bodies instead of surfacing markup", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("<html><script>alert(1)</script></html>", { status: 500 })
    );

    const error = await apiFetch("/api/sessions").catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).detail).toBe("Request failed: 500");
    expect((error as ApiError).detail).not.toContain("<script>");
  });

  it("uses the same 401 handling for apiFetchNoContent", async () => {
    setToken("expired-jwt");
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(401, { detail: "Not authenticated" }));

    await expect(apiFetchNoContent("/api/sessions/1", { method: "DELETE" })).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorized).toHaveBeenCalledOnce();
    expect(getToken()).toBe("");
  });
});
