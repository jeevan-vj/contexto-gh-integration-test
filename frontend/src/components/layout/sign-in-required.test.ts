import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/headers", () => ({
  cookies: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  redirect: (url: string) => {
    throw new Error(`REDIRECT:${url}`);
  },
}));

describe("unauthenticated dashboard", () => {
  it("renders a login-required state", async () => {
    const { SignInRequired } = await import("@/components/layout/sign-in-required");
    const html = renderToStaticMarkup(createElement(SignInRequired));

    expect(html).toContain("Sign in required");
    expect(html).toContain('href="/login"');
  });

  it("redirects the dashboard layout when the session cookie is missing", async () => {
    const { cookies } = await import("next/headers");
    vi.mocked(cookies).mockResolvedValue({ get: () => undefined } as never);
    const { default: DashboardLayout } = await import("@/app/dashboard/layout");

    await expect(DashboardLayout({ children: null })).rejects.toThrow(
      "REDIRECT:/login?next=%2Fdashboard"
    );
  });
});
