import { afterEach, describe, expect, it, vi } from "vitest";

import { createBriefing, fetchBriefings, upsertBriefingIdentities } from "@/lib/api-client";
import { extractBriefingFinalAnswer } from "@/lib/briefing-run";
import type { BriefingRun } from "@/types";

describe("briefing api-client methods", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("fetches briefings for tenant", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(
        new Response(JSON.stringify([{ id: 1, name: "Morning" }]), { status: 200 })
      );

    const response = await fetchBriefings(12);

    expect(fetchMock).toHaveBeenCalledWith(
      "http://localhost:8000/api/briefings?tenant_id=12",
      expect.objectContaining({ headers: expect.any(Object) })
    );
    expect(response[0].id).toBe(1);
  });

  it("creates briefing with expected payload", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(
        new Response(JSON.stringify({ id: 99, name: "Morning" }), { status: 200 })
      );

    await createBriefing({
      tenant_id: 1,
      name: "Morning",
      briefing_type: "morning_focus",
      project_ids: [2, 3],
      schedule_time: "08:00",
      timezone: "Pacific/Auckland",
      enabled: true,
    });

    expect(fetchMock).toHaveBeenCalledWith(
      "http://localhost:8000/api/briefings",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          tenant_id: 1,
          name: "Morning",
          briefing_type: "morning_focus",
          project_ids: [2, 3],
          schedule_time: "08:00",
          timezone: "Pacific/Auckland",
          enabled: true,
        }),
      })
    );
  });

  it("upserts identities", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response(JSON.stringify([]), { status: 200 }));

    await upsertBriefingIdentities({
      tenant_id: 1,
      identities: [{ provider: "github", external_actor_id: "ada" }],
    });

    expect(fetchMock).toHaveBeenCalledWith(
      "http://localhost:8000/api/briefings/identities",
      expect.objectContaining({ method: "PUT" })
    );
  });
});

describe("extractBriefingFinalAnswer", () => {
  it("extracts answer and citations from run output", () => {
    const run: BriefingRun = {
      id: 1,
      briefing_id: 2,
      tenant_id: 1,
      owner_user_id: 1,
      status: "completed",
      window_start: "2026-08-13T00:00:00",
      window_end: "2026-08-13T08:00:00",
      input_text: "x",
      output: {
        final_answer: {
          answer: "Done: checkout fix",
          confidence: 0.9,
          citations: [
            {
              source_name: "acme/shop/commit/1",
              source_type: "github_commit",
              snippet: "fix",
            },
          ],
        },
      },
      error_message: null,
      started_at: "2026-08-13T08:00:00",
      completed_at: "2026-08-13T08:00:01",
    };
    const parsed = extractBriefingFinalAnswer(run);
    expect(parsed.answer).toContain("checkout");
    expect(parsed.citations).toHaveLength(1);
    expect(parsed.confidence).toBe(0.9);
  });
});
