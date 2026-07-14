import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import AutomationsPage from "@/app/dashboard/automations/page";

vi.mock("@/hooks/use-tenant-context", () => ({
  useTenantContext: () => ({ tenantId: null, projectId: null }),
}));

describe("AutomationsPage", () => {
  it("renders tenant selection hint when no tenant is selected", () => {
    const html = renderToStaticMarkup(createElement(AutomationsPage));
    expect(html).toContain("Select a tenant to manage automations");
  });
});

