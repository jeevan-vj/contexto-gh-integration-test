import { expect, test, type Page } from "@playwright/test";

import { mockChatSse } from "./fixtures/mock-chat-sse";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

async function login(page: Page) {
  await page.goto("/login");
  await page.getByPlaceholder("Email").fill("e2e@acme.com");
  await page.getByPlaceholder("Password").fill("securepass123");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/dashboard/);
}

async function chatInput(page: Page) {
  const projectSelect = page.getByRole("combobox", { name: /project/i });
  await expect(projectSelect).toBeVisible({ timeout: 10_000 });
  if ((await projectSelect.inputValue()) === "") {
    await page.getByRole("button", { name: "Create project" }).click();
    await page.getByPlaceholder("Project name").fill("Perf Project");
    await page.getByRole("button", { name: "Add" }).first().click();
  }
  const input = page.getByPlaceholder(/What can I help/i);
  await expect(input).toBeEnabled({ timeout: 10_000 });
  return input;
}

test.describe("chat performance", () => {
  test.setTimeout(45_000);

  test.beforeAll(async ({ request }) => {
    const response = await request.post(`${API_BASE}/api/auth/register`, {
      data: {
        email: "e2e@acme.com",
        password: "securepass123",
        tenant_name: "E2E Tenant",
      },
    });
    if (response.status() !== 200 && response.status() !== 409) {
      throw new Error("Backend must be running for the performance browser suite.");
    }
  });

  test("streams mocked chat with observable timing marks", async ({ page }) => {
    await mockChatSse(page);
    await login(page);
    const input = await chatInput(page);

    await input.fill("Measure mocked streaming");
    await input.press("Enter");
    await expect(page.getByText("mocked response", { exact: false })).toBeVisible();
    await expect(page.getByText("mock-incident.md")).toBeVisible();

    const snapshot = await page.evaluate(() => window.__CONTEXTO_CHAT_PERF__?.snapshot());
    expect(snapshot?.sendToFirstToken).not.toBeNull();
    expect(snapshot?.firstTokenToFirstPaint).not.toBeNull();
    expect(snapshot?.firstTokenToFirstPaint ?? Infinity).toBeLessThan(1_000);

    const longTasks = await page.evaluate(() =>
      performance
        .getEntriesByType("longtask")
        .filter((entry) => entry.duration > 50)
        .map((entry) => entry.duration)
    );
    test.info().annotations.push({
      type: "long-tasks-over-50ms",
      description: longTasks.length === 0 ? "none" : longTasks.join(", "),
    });
  });
});
