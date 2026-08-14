import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  clearBootstrapCache,
  getBootstrapCached,
  invalidateBootstrapCache,
} from "@/lib/bootstrap-cache";

describe("bootstrap cache", () => {
  beforeEach(() => {
    clearBootstrapCache();
  });

  it("deduplicates concurrent requests and serves fresh values", async () => {
    const loader = vi.fn(async () => ["workspace"]);

    const [first, second] = await Promise.all([
      getBootstrapCached("tenants", loader),
      getBootstrapCached("tenants", loader),
    ]);
    const third = await getBootstrapCached("tenants", loader);

    expect(first).toEqual(["workspace"]);
    expect(second).toEqual(["workspace"]);
    expect(third).toEqual(["workspace"]);
    expect(loader).toHaveBeenCalledTimes(1);
  });

  it("reloads stale and explicitly invalidated entries", async () => {
    const loader = vi.fn(async () => loader.mock.calls.length);

    await getBootstrapCached("models", loader, { staleTime: 0 });
    await getBootstrapCached("models", loader, { staleTime: 0 });
    invalidateBootstrapCache("models");
    await getBootstrapCached("models", loader);

    expect(loader).toHaveBeenCalledTimes(3);
  });

  it("does not cache failed requests", async () => {
    const loader = vi.fn()
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce(["recovered"]);

    await expect(getBootstrapCached("projects:1", loader)).rejects.toThrow("offline");
    await expect(getBootstrapCached("projects:1", loader)).resolves.toEqual(["recovered"]);
    expect(loader).toHaveBeenCalledTimes(2);
  });
});
