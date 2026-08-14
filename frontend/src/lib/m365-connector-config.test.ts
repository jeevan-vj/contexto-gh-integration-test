import { describe, expect, it } from "vitest";

import {
  oneNoteSectionKey,
  teamsChannelKey,
  toOneNoteSectionsConfig,
  toTeamsChannelsConfig,
} from "@/lib/m365-connector-config";

describe("m365 connector config helpers", () => {
  it("builds teams channel keys and save payload from discovery IDs", () => {
    const channels = [
      {
        team_id: "T1",
        team_name: "Ops",
        channel_id: "C1",
        channel_name: "incidents",
      },
    ];
    expect(teamsChannelKey(channels[0])).toBe("T1:C1");
    expect(toTeamsChannelsConfig(channels)).toEqual([
      {
        team_id: "T1",
        channel_id: "C1",
        team_name: "Ops",
        channel_name: "incidents",
      },
    ]);
  });

  it("builds onenote section keys and save payload from discovery IDs", () => {
    const sections = [
      {
        owner: "me",
        notebook_id: "N1",
        notebook_name: "KB",
        section_id: "S1",
        section_name: "Incidents",
      },
    ];
    expect(oneNoteSectionKey(sections[0])).toBe("N1:S1");
    expect(toOneNoteSectionsConfig(sections)).toEqual(sections);
  });
});
