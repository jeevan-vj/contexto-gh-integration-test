import type { OneNoteSection, TeamsChannel } from "@/types";

export function teamsChannelKey(channel: Pick<TeamsChannel, "team_id" | "channel_id">): string {
  return `${channel.team_id}:${channel.channel_id}`;
}

export function oneNoteSectionKey(
  section: Pick<OneNoteSection, "notebook_id" | "section_id">
): string {
  return `${section.notebook_id}:${section.section_id}`;
}

export function toTeamsChannelsConfig(channels: TeamsChannel[]): TeamsChannel[] {
  return channels.map((ch) => ({
    team_id: ch.team_id,
    channel_id: ch.channel_id,
    team_name: ch.team_name,
    channel_name: ch.channel_name,
  }));
}

export function toOneNoteSectionsConfig(sections: OneNoteSection[]): OneNoteSection[] {
  return sections.map((section) => ({
    owner: section.owner || "me",
    notebook_id: section.notebook_id,
    section_id: section.section_id,
    notebook_name: section.notebook_name,
    section_name: section.section_name,
  }));
}
