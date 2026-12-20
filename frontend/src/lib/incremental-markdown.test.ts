import { describe, expect, it } from "vitest";

import { keyedBlocks, splitIncrementalMarkdown } from "@/lib/incremental-markdown";

describe("keyedBlocks", () => {
  it("block keys stable as tail grows", () => {
    const early = keyedBlocks(splitIncrementalMarkdown("Alpha.\n\nBeta.\n\nGam").completedBlocks);
    const later = keyedBlocks(splitIncrementalMarkdown("Alpha.\n\nBeta.\n\nGamma.\n\nDel").completedBlocks);
    expect(early).toEqual([
      { key: "0", text: "Alpha." },
      { key: "8", text: "Beta." },
    ]);
    expect(later.slice(0, 2)).toEqual(early);
    expect(later[2]).toEqual({ key: "15", text: "Gamma." });
  });
});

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
