import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

const SCREEN_DIR = path.join(__dirname, "../../tmp/cg1-browser");
const QUESTION =
  "In prod during Flash Friday, checkout payments fail with Gateway timeout on payment-gateway 3.1.9. What similar past incidents do we have and what fixed them?";
const FOLLOW_UP = "What is the likely root cause of SHOP-8841?";

async function loginShopMax(page: Page) {
  await page.goto("/login");
  await page.getByPlaceholder("Email").fill("org-scenario@shopmax.com");
  await page.getByPlaceholder("Password").fill("org-scenario-pass-2026");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/dashboard/);
  await expect(page.getByRole("heading", { name: /What can I help/i })).toBeVisible({
    timeout: 15_000,
  });
}

async function selectCheckoutScope(page: Page) {
  const workspace = page.getByLabel("Select workspace");
  await expect(workspace).toBeVisible({ timeout: 10_000 });
  await workspace.selectOption({ label: "ShopMax Org Scenario" });
  const project = page.getByLabel("Select project");
  await expect(project).toBeVisible();
  await project.selectOption({ label: "Checkout Platform" });
  const chatInput = page.getByPlaceholder(/What can I help/i);
  await expect(chatInput).toBeEnabled({ timeout: 15_000 });
  return chatInput;
}

test.use({
  video: "off",
  trace: "off",
  launchOptions: {
    executablePath: "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  },
});

test.describe("ShopMax incident memory (business use case)", () => {
  test.setTimeout(240_000);

  test("recovers prior checkout timeout resolution with citations", async ({ page }) => {
    await loginShopMax(page);
    await page.screenshot({ path: path.join(SCREEN_DIR, "01-dashboard.png"), fullPage: true });

    const chatInput = await selectCheckoutScope(page);
    await page.screenshot({ path: path.join(SCREEN_DIR, "02-scope-selected.png"), fullPage: true });

    await chatInput.fill(QUESTION);
    await chatInput.press("Enter");

    await expect(page.getByRole("button", { name: "Stop" })).toBeVisible({ timeout: 20_000 });
    await page.screenshot({ path: path.join(SCREEN_DIR, "03-streaming.png"), fullPage: true });

    await expect(page.getByRole("button", { name: "Stop" })).toBeHidden({ timeout: 180_000 });
    await expect(chatInput).toBeEnabled({ timeout: 30_000 });
    await page.screenshot({
      path: path.join(SCREEN_DIR, "04-similar-incident-answer.png"),
      fullPage: true,
    });

    const body = (await page.locator("main").innerText()).toLowerCase();
    const recoveredPrior =
      body.includes("pg-001") ||
      body.includes("shop-2201") ||
      body.includes("pool") ||
      body.includes("3.2.1");
    expect(recoveredPrior, `answer should recall prior resolution; got: ${body.slice(0, 800)}`).toBe(
      true
    );

    const citation = page.getByText(/payment-known-issues|SHOP-2201|SHOP-8841|runbook|kt-session/i).first();
    await expect(citation).toBeVisible({ timeout: 10_000 });

    await chatInput.fill(FOLLOW_UP);
    await chatInput.press("Enter");
    await expect(page.getByRole("button", { name: "Stop" })).toBeHidden({ timeout: 180_000 });
    await page.screenshot({
      path: path.join(SCREEN_DIR, "05-root-cause-followup.png"),
      fullPage: true,
    });

    const follow = (await page.locator("main").innerText()).toLowerCase();
    expect(
      follow.includes("pool") || follow.includes("pg-001") || follow.includes("exhaust"),
      `follow-up should name pool/PG-001; got: ${follow.slice(-800)}`
    ).toBe(true);
  });
});
