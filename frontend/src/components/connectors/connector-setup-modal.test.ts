import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ConnectorSetupModal } from "@/components/connectors/connector-setup-modal";
import type { ConnectorInstance } from "@/types";

function makeInstance(connectorId: string, config: Record<string, unknown> = {}): ConnectorInstance {
  return {
    id: 11,
    tenant_id: 1,
    project_id: 2,
    connector_id: connectorId,
    display_name: connectorId,
    status: "active",
    config,
    last_sync_at: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    error_message: null,
  };
}

describe("ConnectorSetupModal M365", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders teams channel picker when instance is present", () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify([]), { status: 200 }));

    const html = renderToStaticMarkup(
      createElement(ConnectorSetupModal, {
        connectorId: "teams",
        tenantId: 1,
        projectId: 2,
        instance: makeInstance("teams", { auth_mode: "delegated", teams_channels: [] }),
        onClose: () => undefined,
        onComplete: () => undefined,
      })
    );

    expect(html).not.toContain("Connector setup not available");
    expect(html).toContain("Select which Teams channels");
  });

  it("renders onenote section picker when instance is present", () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify([]), { status: 200 }));

    const html = renderToStaticMarkup(
      createElement(ConnectorSetupModal, {
        connectorId: "onenote",
        tenantId: 1,
        projectId: 2,
        instance: makeInstance("onenote", { auth_mode: "delegated", onenote_sections: [] }),
        onClose: () => undefined,
        onComplete: () => undefined,
      })
    );

    expect(html).not.toContain("Connector setup not available");
    expect(html).toContain("Select which OneNote sections");
  });
});
