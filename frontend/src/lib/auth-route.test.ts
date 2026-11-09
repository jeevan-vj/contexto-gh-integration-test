import { describe, expect, it } from "vitest";

import { dashboardLoginRedirect, safeInternalPath } from "@/lib/auth-route";

describe("dashboard route protection", () => {
  it("sends an anonymous dashboard visit to login and keeps the path", () => {
    expect(dashboardLoginRedirect("/dashboard", false)).toBe("/login?next=%2Fdashboard");
    expect(dashboardLoginRedirect("/dashboard/connectors", false)).toBe(
      "/login?next=%2Fdashboard%2Fconnectors"
    );
  });

  it("leaves login and authenticated dashboard requests alone", () => {
    expect(dashboardLoginRedirect("/login", false)).toBeNull();
    expect(dashboardLoginRedirect("/dashboard", true)).toBeNull();
  });

  it("rejects off-site next paths", () => {
    expect(safeInternalPath("https://evil.example/dashboard")).toBe("/dashboard");
    expect(safeInternalPath("//evil.example")).toBe("/dashboard");
    expect(safeInternalPath("/login")).toBe("/dashboard");
    expect(safeInternalPath("/dashboard/ingest")).toBe("/dashboard/ingest");
  });
});
