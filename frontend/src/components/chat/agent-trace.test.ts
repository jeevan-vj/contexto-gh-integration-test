import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { AgentTrace } from "@/components/chat/agent-trace";

describe("AgentTrace", () => {
  it("renders step details and faithfulness", () => {
    const html = renderToStaticMarkup(
      createElement(AgentTrace, {
        steps: [
          { step: "retrieve", detail: "Initial retrieval", data: null },
          { step: "verify", detail: "Unsupported claim removed", data: { faithfulness: 0.74 } },
        ],
        verification: {
          enabled: true,
          faithfulness: 0.74,
          unsupported_claims: ["Claim A"],
          verdict: "partially_grounded",
        },
      })
    );

    expect(html).toContain("Initial retrieval");
    expect(html).toContain("Unsupported claim removed");
    expect(html).toContain("74%");
  });
});
