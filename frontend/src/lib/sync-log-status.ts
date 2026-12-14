import type { SyncLogStatus } from "@/types";

export type SyncLogTone = "active" | "success" | "warning" | "error" | "muted";

const SYNC_LOG_STATUSES: readonly SyncLogStatus[] = [
  "running",
  "completed",
  "completed_with_errors",
  "failed",
  "canceled",
];

export function parseSyncLogStatus(value: string): SyncLogStatus | null {
  return (SYNC_LOG_STATUSES as readonly string[]).includes(value) ? (value as SyncLogStatus) : null;
}

export function describeSyncLogStatus(status: SyncLogStatus): { label: string; tone: SyncLogTone } {
  switch (status) {
    case "running":
      return { label: "running", tone: "active" };
    case "completed":
      return { label: "completed", tone: "success" };
    case "completed_with_errors":
      return { label: "completed with errors", tone: "warning" };
    case "failed":
      return { label: "failed", tone: "error" };
    case "canceled":
      return { label: "canceled", tone: "muted" };
    default: {
      const unhandled: never = status;
      throw new Error(`Unhandled sync log status: ${String(unhandled)}`);
    }
  }
}
