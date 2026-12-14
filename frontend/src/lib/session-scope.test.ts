import { describe, expect, it } from "vitest";

import { sessionMatchesScope } from "@/lib/session-scope";

const scopedSession = { scope_mode: "scoped" as const, tenant_id: 1, project_id: 10 };

describe("sessionMatchesScope", () => {
  it("matches the same tenant and project", () => {
    expect(sessionMatchesScope(scopedSession, { scopeMode: "scoped", tenantId: 1, projectId: 10 })).toBe(true);
  });

  it("rejects a different tenant", () => {
    expect(sessionMatchesScope(scopedSession, { scopeMode: "scoped", tenantId: 2, projectId: 10 })).toBe(false);
  });

  it("rejects a different project when both are set", () => {
    expect(sessionMatchesScope(scopedSession, { scopeMode: "scoped", tenantId: 1, projectId: 11 })).toBe(false);
  });

  it("allows a null project on either side", () => {
    expect(sessionMatchesScope(scopedSession, { scopeMode: "scoped", tenantId: 1, projectId: null })).toBe(true);
    expect(
      sessionMatchesScope({ ...scopedSession, project_id: null }, { scopeMode: "scoped", tenantId: 1, projectId: 11 })
    ).toBe(true);
  });

  it("rejects a scope mode change", () => {
    expect(sessionMatchesScope(scopedSession, { scopeMode: "all_authorized", tenantId: 1, projectId: 10 })).toBe(false);
  });

  it("matches generic sessions regardless of the tenant selector", () => {
    const generic = { scope_mode: "all_authorized" as const, tenant_id: null, project_id: null };
    expect(sessionMatchesScope(generic, { scopeMode: "all_authorized", tenantId: 3, projectId: 4 })).toBe(true);
  });

  it("treats a missing scope_mode as scoped", () => {
    expect(
      sessionMatchesScope({ tenant_id: 1, project_id: 10 }, { scopeMode: "scoped", tenantId: 1, projectId: 10 })
    ).toBe(true);
  });
});
