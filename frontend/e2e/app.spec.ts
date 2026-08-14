import { test, expect, type Page } from "@playwright/test";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

async function login(page: Page) {
  await page.goto("/login");
  await page.getByPlaceholder("Email").fill("e2e@acme.com");
  await page.getByPlaceholder("Password").fill("securepass123");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/dashboard/);
}

async function ensureProjectAndChatReady(page: Page) {
  const projectSelect = page.getByRole("combobox", { name: /project/i });
  await expect(projectSelect).toBeVisible({ timeout: 5000 });
  const projectValue = await projectSelect.inputValue();
  if (projectValue?.includes("No projects")) {
    await page.getByRole("button", { name: "Create project" }).click();
    await page.getByPlaceholder("Project name").fill("E2E Project");
    await page.getByRole("button", { name: "Add" }).first().click();
  }
  const chatInput = page.getByPlaceholder(/What can I help/i);
  await expect(chatInput).toBeEnabled({ timeout: 10_000 });
  return chatInput;
}

test.describe("Contexto E2E", () => {
  test.beforeAll(async ({ request }) => {
    // Ensure test user exists (register or login)
    const register = await request.post(`${API_BASE}/api/auth/register`, {
      data: {
        email: "e2e@acme.com",
        password: "securepass123",
        tenant_name: "E2E Tenant",
      },
    });
    if (register.status() !== 200 && register.status() !== 409) {
      const login = await request.post(`${API_BASE}/api/auth/login`, {
        data: { email: "e2e@acme.com", password: "securepass123" },
      });
      if (login.status() !== 200) {
        throw new Error("Backend not reachable. Start backend: cd backend && uvicorn app.main:app --port 8000");
      }
    }
  });

  test("login and see dashboard", async ({ page }) => {
    await login(page);
    await expect(page.getByRole("heading", { name: /What can I help/i })).toBeVisible({ timeout: 10_000 });
  });

  test("create workspace and project from dashboard", async ({ page }) => {
    await login(page);
    await ensureProjectAndChatReady(page);
  });

  test("chat clarify fast path returns a clarification", async ({ page }) => {
    await login(page);
    const chatInput = await ensureProjectAndChatReady(page);

    // "help" triggers the gatekeeper clarify fast-path, which streams a short
    // clarification without invoking the LLM (completes in ~10ms). We assert the
    // observable outcome — the clarification message — not the transient Stop button.
    await chatInput.fill("help");
    await chatInput.press("Enter");

    await expect(page.getByText(/clarify your question/i).first()).toBeVisible({ timeout: 15_000 });
    // Input should be re-enabled and empty once the fast-path completes.
    await expect(chatInput).toBeEnabled({ timeout: 10_000 });
    await expect(chatInput).toHaveValue("");
  });

  test("stop button cancels an in-flight generation", async ({ page }) => {
    await login(page);
    const chatInput = await ensureProjectAndChatReady(page);

    // A substantive knowledge query triggers retrieval + synthesis, which keeps
    // `loading` true long enough for the Stop button to be reliably observable
    // (unlike the instant clarify path).
    await chatInput.fill("What payment gateway issues are known? Explain in detail.");
    await chatInput.press("Enter");

    const stopBtn = page.getByRole("button", { name: "Stop" });
    await expect(stopBtn).toBeVisible({ timeout: 20_000 });

    await stopBtn.click();

    // After cancelling, Stop disappears and the composer is ready for the next message.
    await expect(stopBtn).toBeHidden({ timeout: 15_000 });
    await expect(chatInput).toBeEnabled({ timeout: 10_000 });
  });

  test("briefings create run and show output drawer", async ({ page }) => {
    await login(page);
    await ensureProjectAndChatReady(page);

    await page.goto("/dashboard/briefings");
    await expect(page.getByRole("heading", { name: "Briefings" })).toBeVisible({ timeout: 10_000 });

    await page.getByRole("button", { name: "Identities" }).click();
    await page.getByPlaceholder("GitHub login").fill("e2e-user");
    await page.getByRole("button", { name: "Save identities" }).click();

    await page.getByRole("button", { name: "New briefing" }).click();
    await page.locator("input").first().fill("E2E Morning Focus");
    const projectCheckbox = page.locator('label:has(input[type="checkbox"])').first();
    await projectCheckbox.click();
    await page.getByRole("button", { name: "Create briefing" }).click();

    await expect(page.getByText("E2E Morning Focus")).toBeVisible({ timeout: 10_000 });
    await page.getByRole("button", { name: "Run now" }).first().click();
    await expect(page.getByText(/runs/i).first()).toBeVisible({ timeout: 30_000 });
  });
});
