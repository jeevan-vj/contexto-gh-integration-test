import { describe, expect, it } from "vitest";

import {
  MAX_MOUNTED_TRANSCRIPT_ROWS,
  computeTranscriptWindow,
} from "@/lib/transcript-window";

describe("computeTranscriptWindow", () => {
  it("mounts the full list when under the soft cap", () => {
    expect(computeTranscriptWindow(40, 0, 800)).toEqual({ start: 0, end: 40 });
  });

  it("never mounts more than the soft cap", () => {
    const window = computeTranscriptWindow(500, 20_000, 800);
    expect(window.end - window.start).toBeLessThanOrEqual(MAX_MOUNTED_TRANSCRIPT_ROWS);
    expect(window.start).toBeGreaterThan(0);
  });

  it("keeps the start window near the top when scrolled to origin", () => {
    const window = computeTranscriptWindow(500, 0, 800);
    expect(window.start).toBe(0);
    expect(window.end).toBeLessThanOrEqual(MAX_MOUNTED_TRANSCRIPT_ROWS);
  });
});
