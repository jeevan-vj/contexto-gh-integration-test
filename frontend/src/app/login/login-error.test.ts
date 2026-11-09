import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { AuthErrorNotice } from "@/app/login/auth-error-notice";
import { safeErrorDetail } from "@/lib/api-error";

describe("login error rendering", () => {
  it("shows the backend detail as text", () => {
    const message = safeErrorDetail(401, JSON.stringify({ detail: "Account locked" }));
    const html = renderToStaticMarkup(createElement(AuthErrorNotice, { message }));

    expect(message).toBe("Account locked");
    expect(html).toContain("Account locked");
    expect(html).toContain("<p");
  });

  it("does not render HTML from a backend detail", () => {
    const message = safeErrorDetail(
      400,
      JSON.stringify({ detail: "<script>alert(1)</script>Invalid email" })
    );
    const html = renderToStaticMarkup(createElement(AuthErrorNotice, { message }));

    expect(html).not.toContain("<script>");
    expect(html).toContain("Invalid email");
    expect(html).toContain("&lt;script&gt;");
  });

  it("joins validation messages and ignores an HTML document", () => {
    expect(safeErrorDetail(422, JSON.stringify({ detail: [{ msg: "field required" }] }))).toBe(
      "field required"
    );
    expect(safeErrorDetail(502, "<html><body>bad gateway</body></html>")).toBe("Request failed: 502");
  });
});
