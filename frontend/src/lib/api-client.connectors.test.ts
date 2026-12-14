import { afterEach, describe, expect, it, vi } from "vitest";

import {
  cancelConnectorSync,
  fetchOneNoteSections,
  fetchTeamsChannels,
  updateConnectorInstance,
} from "@/lib/api-client";

describe("connector sync cancel", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("posts to the cancel endpoint and returns the request status", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(
        new Response(JSON.stringify({ status: "cancel_requested", sync_log_id: 5 }), { status: 200 })
      );

    const response = await cancelConnectorSync(12);

    expect(fetchMock).toHaveBeenCalledWith(
      "http://localhost:8000/api/connectors/instances/12/sync/cancel",
      expect.objectContaining({ method: "POST" })
    );
    expect(response).toEqual({ status: "cancel_requested", sync_log_id: 5 });
  });
});

describe("connector api-client M365 methods", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("fetches teams channels from discovery endpoint", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify([
          {
            team_id: "T1",
            team_name: "Ops",
            channel_id: "C1",
            channel_name: "incidents",
          },
        ]),
        { status: 200 }
      )
    );

    const response = await fetchTeamsChannels(42);

    expect(fetchMock).toHaveBeenCalledWith(
      "http://localhost:8000/api/connectors/instances/42/teams-channels",
      expect.objectContaining({ headers: expect.any(Object) })
    );
    expect(response[0].channel_id).toBe("C1");
  });

  it("fetches onenote sections from discovery endpoint", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify([
          {
            owner: "me",
            notebook_id: "N1",
            notebook_name: "KB",
            section_id: "S1",
            section_name: "Incidents",
          },
        ]),
        { status: 200 }
      )
    );

    const response = await fetchOneNoteSections(7);

    expect(fetchMock).toHaveBeenCalledWith(
      "http://localhost:8000/api/connectors/instances/7/onenote-sections",
      expect.objectContaining({ headers: expect.any(Object) })
    );
    expect(response[0].section_id).toBe("S1");
  });

  it("patches teams_channels and onenote_sections on update", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response(JSON.stringify({ id: 1 }), { status: 200 }));

    await updateConnectorInstance(9, {
      teams_channels: [
        { team_id: "T1", team_name: "Support", channel_id: "C1", channel_name: "Incidents" },
      ],
      onenote_sections: [
        {
          owner: "me",
          notebook_id: "N1",
          notebook_name: "Knowledge",
          section_id: "S1",
          section_name: "Incidents",
        },
      ],
    });

    const [, init] = fetchMock.mock.calls[0];
    const parsed = JSON.parse(String(init?.body));
    expect(parsed.teams_channels).toEqual([
      { team_id: "T1", team_name: "Support", channel_id: "C1", channel_name: "Incidents" },
    ]);
    expect(parsed.onenote_sections).toEqual([
      {
        owner: "me",
        notebook_id: "N1",
        notebook_name: "Knowledge",
        section_id: "S1",
        section_name: "Incidents",
      },
    ]);
  });
});
