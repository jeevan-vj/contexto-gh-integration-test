import type { Page } from "@playwright/test";

const sse = (event: string, data: unknown) =>
  `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

export async function mockChatSse(page: Page): Promise<void> {
  await page.route("**/api/chat", async (route) => {
    const body = [
      sse("status", { stage: "retrieving", message: "Searching knowledge base…" }),
      sse("token", { text: "The " }),
      sse("token", { text: "mocked response " }),
      sse("token", { text: "is streaming." }),
      sse("citation", {
        source_name: "mock-incident.md",
        source_type: "document",
        snippet: "Mock incident evidence",
      }),
      sse("done", {
        confidence: 0.9,
        user_message_id: 1001,
        assistant_message_id: 1002,
      }),
    ].join("");

    await route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      headers: { "Cache-Control": "no-cache" },
      body,
    });
  });
}
