import { afterEach, describe, expect, it, vi } from "vitest";

import { createAutomation, fetchAutomations } from "@/lib/api-client";

describe("automation api-client methods", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("fetches automations for tenant", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(
        new Response(JSON.stringify([{ id: 1, name: "Issue triage" }]), { status: 200 })
      );

    const response = await fetchAutomations(12);

    expect(fetchMock).toHaveBeenCalledWith(
      "http://localhost:8000/api/automations?tenant_id=12",
      expect.objectContaining({ headers: expect.any(Object) })
    );
    expect(response[0].id).toBe(1);
  });

  it("creates automation with expected payload", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(
        new Response(JSON.stringify({ id: 99, name: "Issue triage" }), { status: 200 })
      );

    await createAutomation({
      tenant_id: 1,
      connector_instance_id: 7,
      name: "Issue triage",
      event_type: "issues",
      event_filter: { action: "opened" },
      agent_mode: "triage",
      enabled: true,
    });

    const [, init] = fetchMock.mock.calls[0];
    const parsed = JSON.parse(String(init?.body));
    expect(parsed.connector_instance_id).toBe(7);
    expect(parsed.event_filter.action).toBe("opened");
    expect(parsed.agent_mode).toBe("triage");
  });
});

