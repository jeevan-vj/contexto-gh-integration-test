import { describe, expect, it } from "vitest";

import { buildChatRequestBody } from "@/lib/chat-request";

const baseArgs = {
  message: "Find current guidance",
  tenantId: 7,
  projectId: 9,
  sessionId: 11,
  parentMessageId: null,
  chatHistory: [],
  attachments: [],
  modelId: null,
  agentMode: "pipeline" as const,
  researchMode: false,
  regenerateAssistantMessageId: null,
  editUserMessageId: null,
};

describe("buildChatRequestBody", () => {
  it("defaults web search to false", () => {
    expect(buildChatRequestBody(baseArgs).web_search).toBe(false);
  });

  it("includes an explicit per-message web search request", () => {
    expect(
      buildChatRequestBody({
        ...baseArgs,
        webSearch: true,
      }).web_search
    ).toBe(true);
  });

  it("defaults to scoped mode with tenant/project", () => {
    const body = buildChatRequestBody(baseArgs);
    expect(body.scope_mode).toBe("scoped");
    expect(body.tenant_id).toBe(7);
    expect(body.project_id).toBe(9);
  });

  it("omits tenant/project and attachments for all_authorized", () => {
    const body = buildChatRequestBody({
      ...baseArgs,
      scopeMode: "all_authorized",
      tenantId: null,
      projectId: null,
      attachments: [
        { url: "/x", filename: "x.txt", content_type: "text/plain" },
      ],
    });
    expect(body.scope_mode).toBe("all_authorized");
    expect(body.tenant_id).toBeNull();
    expect(body.project_id).toBeNull();
    expect(body.attachments).toEqual([]);
  });
});
