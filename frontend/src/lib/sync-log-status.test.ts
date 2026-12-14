import { describe, expect, it } from "vitest";

import { describeSyncLogStatus, parseSyncLogStatus } from "@/lib/sync-log-status";

describe("sync log status", () => {
  it("labels every backend status", () => {
    expect(describeSyncLogStatus("running")).toEqual({ label: "running", tone: "active" });
    expect(describeSyncLogStatus("completed")).toEqual({ label: "completed", tone: "success" });
    expect(describeSyncLogStatus("completed_with_errors")).toEqual({
      label: "completed with errors",
      tone: "warning",
    });
    expect(describeSyncLogStatus("failed")).toEqual({ label: "failed", tone: "error" });
    expect(describeSyncLogStatus("canceled")).toEqual({ label: "canceled", tone: "muted" });
  });

  it("maps unknown strings to null so callers can fall back", () => {
    expect(parseSyncLogStatus("canceled")).toBe("canceled");
    expect(parseSyncLogStatus("stale")).toBeNull();
  });
});
