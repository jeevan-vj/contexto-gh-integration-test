import { describe, expect, it } from "vitest";

import { splitIncrementalMarkdown } from "@/lib/incremental-markdown";

describe("splitIncrementalMarkdown", () => {
  it("completes paragraphs only after the next paragraph delimiter", () => {
    expect(splitIncrementalMarkdown("First paragraph.\n\nSecond paragraph")).toEqual({
      completedBlocks: ["First paragraph."],
      tail: "Second paragraph",
    });
  });

  it("keeps an unfinished fenced code block in the tail", () => {
    expect(
      splitIncrementalMarkdown("Introduction.\n\n```ts\nconst incidentId = request.id;")
    ).toEqual({
      completedBlocks: ["Introduction."],
      tail: "```ts\nconst incidentId = request.id;",
    });
  });

  it("completes a fenced code block only after its closing fence and delimiter", () => {
    expect(splitIncrementalMarkdown("```ts\nconst ok = true;\n```\n\nNext paragraph")).toEqual({
      completedBlocks: ["```ts\nconst ok = true;\n```"],
      tail: "Next paragraph",
    });
  });
});
