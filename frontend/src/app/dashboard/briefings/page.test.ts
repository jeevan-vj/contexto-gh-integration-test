import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import BriefingsPage from "@/app/dashboard/briefings/page";

vi.mock("@/hooks/use-tenant-context", () => ({
  useTenantContext: () => ({ tenantId: null, projectId: null }),
}));

vi.mock("@/hooks/use-dashboard-bootstrap", () => ({
  useDashboardBootstrap: () => ({ projects: [], tenants: [], models: [], isLoading: false, reload: () => {} }),
}));

describe("BriefingsPage", () => {
  it("renders tenant selection hint when no tenant is selected", () => {
    const html = renderToStaticMarkup(createElement(BriefingsPage));
    expect(html).toContain("Select a tenant to manage briefings");
  });
});
