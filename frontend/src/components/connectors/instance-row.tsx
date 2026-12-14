"use client";

import { useState, useEffect, useRef } from "react";
import {
  RefreshCw,
  Settings,
  Trash2,
  AlertCircle,
  CheckCircle,
  Pause,
  Loader2,
  Square,
  Zap,
} from "lucide-react";
import type { ConnectorInstance, SyncStatus } from "@/types";
import {
  cancelConnectorSync,
  triggerConnectorSync,
  deleteConnectorInstance,
  fetchSyncStatus,
} from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { ConnectorIcon } from "./connector-icons";

export const DISCONNECT_CONFIRM_MESSAGE =
  "Disconnect this connector? Its synced content will be removed from the knowledge base and will no longer be cited.";

export function disconnectErrorMessage(error: unknown): string {
  if (error instanceof ApiError && error.detail) return error.detail;
  return "Could not disconnect this connector. Try again.";
}

interface InstanceRowProps {
  instance: ConnectorInstance;
  onSyncLogs: (instanceId: number) => void;
  onConfigure: (instance: ConnectorInstance) => void;
  onRefresh: () => void;
}

function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, { icon: React.ReactNode; className: string }> = {
    active: { icon: <CheckCircle size={12} />, className: "text-green-400 bg-green-600/10" },
    syncing: { icon: <Loader2 size={12} className="animate-spin" />, className: "text-accent bg-accent/10" },
    paused: { icon: <Pause size={12} />, className: "text-yellow-400 bg-yellow-600/10" },
    error: { icon: <AlertCircle size={12} />, className: "text-red-400 bg-red-600/10" },
  };
  const s = styles[status] || styles.active;

  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${s.className}`}>
      {s.icon}
      {status}
    </span>
  );
}

function timeAgo(dateStr: string | null): string {
  if (!dateStr) return "Never";
  const diff = Date.now() - new Date(dateStr).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "Just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return `${days}d ago`;
}

function formatElapsed(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${mins}m ${secs}s`;
}

export function InstanceRow({ instance, onSyncLogs, onConfigure, onRefresh }: InstanceRowProps) {
  const [syncing, setSyncing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);
  const [syncStatus, setSyncStatus] = useState<SyncStatus | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const configSummary = (() => {
    const c = instance.config || {};
    if (instance.connector_id === "github") {
      const repos = (c.repos as string[]) || [];
      return `${repos.length} ${repos.length === 1 ? "repo" : "repos"}`;
    }
    if (instance.connector_id === "slack") {
      const ch = (c.channels as string[]) || [];
      return `${ch.length} ${ch.length === 1 ? "channel" : "channels"}`;
    }
    if (instance.connector_id === "confluence") {
      const sp = (c.spaces as string[]) || [];
      return `${sp.length} ${sp.length === 1 ? "space" : "spaces"}`;
    }
    if (instance.connector_id === "jira") {
      const pr = (c.projects as string[]) || [];
      return `${pr.length} ${pr.length === 1 ? "project" : "projects"}`;
    }
    if (instance.connector_id === "azure_devops") {
      const projects = (c.projects as string[]) || [];
      return `${projects.length} ${projects.length === 1 ? "project" : "projects"}`;
    }
    if (instance.connector_id === "sharepoint") {
      const sites = (c.sites as string[]) || [];
      return `${sites.length} ${sites.length === 1 ? "site" : "sites"}`;
    }
    if (instance.connector_id === "teams") {
      const channels = (c.teams_channels as unknown[]) || [];
      return `${channels.length} ${channels.length === 1 ? "channel" : "channels"}`;
    }
    if (instance.connector_id === "onenote") {
      const sections = (c.onenote_sections as unknown[]) || [];
      return `${sections.length} ${sections.length === 1 ? "section" : "sections"}`;
    }
    return "configured";
  })();

  function startPolling() {
    setSyncing(true);
    if (pollRef.current) clearInterval(pollRef.current);
    pollRef.current = setInterval(async () => {
      try {
        const status = await fetchSyncStatus(instance.id);
        setSyncStatus(status);
        if (!status.is_syncing) {
          stopPolling();
          onRefresh();
        }
      } catch {
        stopPolling();
      }
    }, 2000);
  }

  function stopPolling() {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
    setSyncing(false);
    setStopping(false);
    setSyncStatus(null);
  }

  useEffect(() => {
    fetchSyncStatus(instance.id).then((status) => {
      if (status.is_syncing) {
        setSyncStatus(status);
        startPolling();
      }
    }).catch(() => {});

    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [instance.id]);

  async function handleSync() {
    try {
      await triggerConnectorSync(instance.id);
      startPolling();
    } catch {
      setSyncing(false);
    }
  }

  async function handleStop() {
    setStopping(true);
    try {
      await cancelConnectorSync(instance.id);
    } catch {
      setStopping(false);
    }
  }

  async function handleDelete() {
    if (!confirm(DISCONNECT_CONFIRM_MESSAGE)) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteConnectorInstance(instance.id);
      onRefresh();
    } catch (error) {
      setDeleteError(disconnectErrorMessage(error));
    } finally {
      setDeleting(false);
    }
  }

  const isSyncing = syncing || syncStatus?.is_syncing;
  const displayStatus = isSyncing ? "syncing" : instance.status;

  return (
    <div className={`rounded-xl border bg-input-bg p-4 transition-all ${
      isSyncing ? "border-accent/40" : "border-input-border"
    }`}>
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="relative">
            <ConnectorIcon icon={instance.connector_id} />
            {isSyncing && (
              <div className="absolute -bottom-0.5 -right-0.5 h-3 w-3 rounded-full bg-accent flex items-center justify-center">
                <Zap size={8} className="text-white" />
              </div>
            )}
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <h3 className="text-sm font-semibold truncate">{instance.display_name}</h3>
              <StatusBadge status={displayStatus} />
            </div>
            <p className="text-xs text-sidebar-text-muted">
              {configSummary} &middot; Last sync: {timeAgo(instance.last_sync_at)}
            </p>
            {instance.error_message && !isSyncing && (
              <p className="mt-1 text-xs text-red-400 truncate">{instance.error_message}</p>
            )}
            {deleteError && <p className="mt-1 text-xs text-red-400">{deleteError}</p>}
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-1">
          <button
            onClick={handleSync}
            disabled={isSyncing || instance.status === "paused"}
            className="rounded-lg p-2 text-sidebar-text-muted transition-colors hover:bg-sidebar-hover hover:text-main-text disabled:opacity-40"
            title="Sync now"
          >
            {isSyncing ? <Loader2 size={16} className="animate-spin" /> : <RefreshCw size={16} />}
          </button>
          {isSyncing && (
            <button
              onClick={handleStop}
              disabled={stopping}
              className="rounded-lg p-2 text-sidebar-text-muted transition-colors hover:bg-red-600/20 hover:text-red-400 disabled:opacity-40"
              title={stopping ? "Stopping sync" : "Stop sync"}
            >
              <Square size={16} />
            </button>
          )}
          <button
            onClick={() => onConfigure(instance)}
            className="rounded-lg p-2 text-sidebar-text-muted transition-colors hover:bg-sidebar-hover hover:text-main-text"
            title="Settings"
          >
            <Settings size={16} />
          </button>
          <button
            onClick={() => onSyncLogs(instance.id)}
            className="rounded-lg px-2 py-1 text-xs text-sidebar-text-muted transition-colors hover:bg-sidebar-hover hover:text-main-text"
            title="View sync logs"
          >
            Logs
          </button>
          <button
            onClick={handleDelete}
            disabled={deleting || isSyncing}
            className="rounded-lg p-2 text-sidebar-text-muted transition-colors hover:bg-red-600/20 hover:text-red-400 disabled:opacity-40"
            title="Disconnect"
          >
            <Trash2 size={16} />
          </button>
        </div>
      </div>

      {/* Live sync progress bar */}
      {isSyncing && syncStatus && (
        <div className="mt-3 space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="flex items-center gap-1.5 text-accent">
              <Loader2 size={12} className="animate-spin" />
              {stopping ? "Stopping after the current batch..." : syncStatus.status_message || "Syncing..."}
            </span>
            <span className="text-sidebar-text-muted">
              {syncStatus.items_synced > 0 && `${syncStatus.items_synced} items`}
              {syncStatus.elapsed_seconds != null && syncStatus.elapsed_seconds > 0 && (
                <> &middot; {formatElapsed(syncStatus.elapsed_seconds)}</>
              )}
            </span>
          </div>
          <div className="h-1 w-full overflow-hidden rounded-full bg-input-border">
            <div className="h-full animate-pulse rounded-full bg-accent" style={{ width: "100%" }} />
          </div>
        </div>
      )}
    </div>
  );
}
