"use client";

import { useState, useEffect } from "react";
import { X, Loader2, CheckCircle, XCircle, Clock, AlertTriangle, Ban } from "lucide-react";
import type { SyncLog } from "@/types";
import { fetchSyncLogs } from "@/lib/api-client";
import { describeSyncLogStatus, parseSyncLogStatus, type SyncLogTone } from "@/lib/sync-log-status";

interface SyncLogDrawerProps {
  instanceId: number;
  onClose: () => void;
}

const TONE_TEXT: Record<SyncLogTone, string> = {
  active: "text-accent",
  success: "text-green-400",
  warning: "text-yellow-400",
  error: "text-red-400",
  muted: "text-sidebar-text-muted",
};

function SyncStatusIcon({ status }: { status: string }) {
  const parsed = parseSyncLogStatus(status);
  if (parsed === null) return <Clock size={14} className="text-sidebar-text-muted" />;
  const className = TONE_TEXT[describeSyncLogStatus(parsed).tone];
  switch (parsed) {
    case "running":
      return <Loader2 size={14} className={`animate-spin ${className}`} />;
    case "completed":
      return <CheckCircle size={14} className={className} />;
    case "completed_with_errors":
      return <AlertTriangle size={14} className={className} />;
    case "failed":
      return <XCircle size={14} className={className} />;
    case "canceled":
      return <Ban size={14} className={className} />;
    default: {
      const unhandled: never = parsed;
      throw new Error(`Unhandled sync log status: ${String(unhandled)}`);
    }
  }
}

function SyncStatusLabel({ status }: { status: string }) {
  const parsed = parseSyncLogStatus(status);
  if (parsed === null) return <span className="text-xs text-sidebar-text-muted">{status}</span>;
  const { label, tone } = describeSyncLogStatus(parsed);
  return <span className={`text-xs ${TONE_TEXT[tone]}`}>{label}</span>;
}

function formatDate(dateStr: string): string {
  return new Date(dateStr).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function SyncLogDrawer({ instanceId, onClose }: SyncLogDrawerProps) {
  const [logs, setLogs] = useState<SyncLog[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    const loadLogs = () =>
      fetchSyncLogs(instanceId)
        .then((data) => { if (!cancelled) setLogs(data); })
        .catch(() => { if (!cancelled) setLogs([]); })
        .finally(() => { if (!cancelled) setLoading(false); });

    loadLogs();
    const interval = setInterval(loadLogs, 3000);
    return () => { cancelled = true; clearInterval(interval); };
  }, [instanceId]);

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40">
      <div className="h-full w-full max-w-md border-l border-input-border bg-main-bg shadow-2xl">
        <div className="flex items-center justify-between border-b border-input-border p-4">
          <h2 className="text-base font-semibold">Sync History</h2>
          <button
            onClick={onClose}
            className="rounded-lg p-1 text-sidebar-text-muted hover:bg-sidebar-hover hover:text-main-text"
            title="Close sync log"
          >
            <X size={20} />
          </button>
        </div>

        <div className="overflow-y-auto p-4 h-[calc(100%-57px)]">
          {loading ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 size={20} className="animate-spin text-accent" />
            </div>
          ) : logs.length === 0 ? (
            <p className="py-12 text-center text-sm text-sidebar-text-muted">No sync history yet.</p>
          ) : (
            <div className="space-y-3">
              {logs.map((log) => (
                <div key={log.id} className="rounded-lg border border-input-border p-3">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <SyncStatusIcon status={log.status} />
                      <span className="text-xs font-medium capitalize">{log.sync_type}</span>
                      <SyncStatusLabel status={log.status} />
                    </div>
                    <span className="text-[11px] text-sidebar-text-muted">{formatDate(log.started_at)}</span>
                  </div>
                  {log.status_message && (
                    <p className={`mt-1 text-xs ${log.status === "running" ? "text-accent" : "text-sidebar-text-muted"}`}>
                      {log.status === "running" && <Loader2 size={10} className="mr-1 inline animate-spin" />}
                      {log.status_message}
                    </p>
                  )}
                  <div className="mt-1 flex items-center gap-3 text-xs text-sidebar-text-muted">
                    <span>{log.items_synced} items synced</span>
                    {log.completed_at && (
                      <span>
                        Duration:{" "}
                        {Math.round((new Date(log.completed_at).getTime() - new Date(log.started_at).getTime()) / 1000)}s
                      </span>
                    )}
                  </div>
                  {log.error_message && (
                    <p className="mt-1 truncate text-xs text-red-400">{log.error_message}</p>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
