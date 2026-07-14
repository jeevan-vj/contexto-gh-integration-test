import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ModeResultPanel } from "@/components/chat/mode-result-panel";

describe("ModeResultPanel", () => {
  it("renders root-cause hypotheses", () => {
    const html = renderToStaticMarkup(
      createElement(ModeResultPanel, {
        mode: "root_cause",
        summary: {
          root_causes: [{ hypothesis: "Database saturation" }, { hypothesis: "Cache stampede" }],
        },
      })
    );
    expect(html).toContain("Database saturation");
    expect(html).toContain("root cause");
  });

  it("renders policy verdict badge", () => {
    const html = renderToStaticMarkup(
      createElement(ModeResultPanel, {
        mode: "policy_compliance",
        summary: { policy_verdict: "policy_grounded", exception_required: false },
      })
    );
    expect(html).toContain("policy_grounded");
    expect(html).toContain("Policy verdict");
  });
});
