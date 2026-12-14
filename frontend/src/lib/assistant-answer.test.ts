import { describe, expect, it } from "vitest";

import { normalizeAssistantAnswer } from "@/lib/assistant-answer";

describe("normalizeAssistantAnswer", () => {
  it("unwraps synthesis JSON wrapper", () => {
    const raw = JSON.stringify({
      answer: "Formatted answer",
      confidence: 0.8,
      citation_ids: ["a"],
    });
    expect(normalizeAssistantAnswer(raw)).toBe("Formatted answer");
  });

  it("strips Evidence heading and echoed chunk JSON", () => {
    const raw = [
      "This is a technical support project for an e-commerce platform.",
      "",
      "Evidence:",
      "[",
      "  {",
      '    "id": "abc",',
      '    "source_name": "kt-session-checkout-flow.md",',
      '    "source_type": "document",',
      '    "snippet": "Knowledge Transfer",',
      '    "source_url": "/api/documents/1/1/kt.md"',
      "  }",
      "]",
    ].join("\n");

    expect(normalizeAssistantAnswer(raw)).toBe(
      "This is a technical support project for an e-commerce platform."
    );
  });

  it("strips bold Evidence heading", () => {
    const raw =
      "Short answer.\n\n**Evidence:**\n" +
      JSON.stringify([{ id: "1", source_name: "a.md", snippet: "x" }]);
    expect(normalizeAssistantAnswer(raw)).toBe("Short answer.");
  });

  it("strips trailing evidence JSON array without heading", () => {
    const payload = JSON.stringify([
      {
        id: "chunk-1",
        source_name: "payment_gateway.py",
        source_type: "source_code",
        snippet: "class PaymentGateway:",
      },
    ]);
    const raw = `The gateway handles charges.\n\n${payload}`;
    expect(normalizeAssistantAnswer(raw)).toBe("The gateway handles charges.");
  });

  it("keeps ordinary prose that mentions evidence", () => {
    const raw = "Based on the evidence in the KB, checkout uses Stripe.";
    expect(normalizeAssistantAnswer(raw)).toBe(raw);
  });

  it("strips citations delimiter tail", () => {
    const raw = "Hello world\n___CITATIONS_JSON___\n{\"citation_ids\":[]}";
    expect(normalizeAssistantAnswer(raw)).toBe("Hello world");
  });

  it("strips a truncated citations delimiter", () => {
    const raw = "Hello world\n___CITATIONS_JSON\n{\"citation_ids\":[]}";
    expect(normalizeAssistantAnswer(raw)).toBe("Hello world");
  });
});
