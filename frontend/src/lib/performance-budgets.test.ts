import { describe, expect, it } from "vitest";

import budgets from "../../performance-budgets.json";

describe("performance budgets", () => {
  it("defines positive dashboard and chat performance thresholds", () => {
    expect(budgets.dashboardJsGzipKb).toBeGreaterThan(0);
    expect(budgets.firstTokenToPaintMsP95).toBeGreaterThan(0);
    expect(budgets.streamingCommitMsMax).toBeGreaterThan(0);
    expect(budgets.maxMountedTranscriptRows).toBeGreaterThan(0);
    expect(budgets.longTaskMsMax).toBeGreaterThan(0);
  });
});
