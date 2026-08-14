"use client";

import { useState, useEffect, useCallback } from "react";
import dynamic from "next/dynamic";
import { Plug } from "lucide-react";
import { useTenantContext } from "@/hooks/use-tenant-context";
import { fetchConnectorInstances, fetchConnectorInstance } from "@/lib/api-client";
import type { ConnectorInstance } from "@/types";
import { ConnectorCatalog } from "@/components/connectors/connector-catalog";
import { ConnectedInstances } from "@/components/connectors/connected-instances";
import { SyncLogDrawer } from "@/components/connectors/sync-log-drawer";

const ConnectorSetupModal = dynamic(
  () =>
    import("@/components/connectors/connector-setup-modal").then((module) => ({
      default: module.ConnectorSetupModal,
    })),
  { ssr: false }
);

type Tab = "featured" | "all" | "connected";

export default function ConnectorsPage() {
  const { tenantId, projectId } = useTenantContext();
  const [instances, setInstances] = useState<ConnectorInstance[]>([]);
  const [activeTab, setActiveTab] = useState<Tab>("featured");
  const [setupConnectorId, setSetupConnectorId] = useState<string | null>(null);
  const [setupInstance, setSetupInstance] = useState<ConnectorInstance | null>(null);
  const [syncLogInstanceId, setSyncLogInstanceId] = useState<number | null>(null);
  const [configInstance, setConfigInstance] = useState<ConnectorInstance | null>(null);

  const loadInstances = useCallback(async () => {
    if (!tenantId) return;
    try {
      const data = await fetchConnectorInstances(tenantId);
      setInstances(data);
    } catch {
      setInstances([]);
    }
  }, [tenantId]);

  useEffect(() => {
    loadInstances();
    const interval = setInterval(loadInstances, 10000);
    return () => clearInterval(interval);
  }, [loadInstances]);

  // Handle OAuth callback redirect
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const connected = params.get("connected");
    const instanceId = params.get("instance_id");

    if (connected && instanceId) {
      window.history.replaceState({}, "", "/dashboard/connectors");
      (async () => {
        try {
          const inst = await fetchConnectorInstance(Number(instanceId));
          setSetupConnectorId(connected);
          setSetupInstance(inst);
          await loadInstances();
        } catch {
          // ignore
        }
      })();
    }
  }, [loadInstances]);

  function handleConnect(connectorId: string) {
    const existing = instances.find((i) => i.connector_id === connectorId);
    if (existing) {
      setSetupConnectorId(connectorId);
      setSetupInstance(existing);
    } else {
      setSetupConnectorId(connectorId);
      setSetupInstance(null);
    }
  }

  if (!tenantId) {
    return (
      <div className="flex h-full items-center justify-center">
        <p className="text-sm text-sidebar-text-muted">Select a tenant to manage connectors.</p>
      </div>
    );
  }

  const tabs: { id: Tab; label: string; count?: number }[] = [
    { id: "featured", label: "Featured" },
    { id: "all", label: "All" },
    { id: "connected", label: "Connected", count: instances.length },
  ];

  return (
    <div className="flex h-full flex-col">
      {/* Header */}
      <div className="border-b border-input-border px-6 py-5">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent/10 text-accent">
            <Plug size={20} />
          </div>
          <div>
            <h1 className="text-lg font-semibold">Connectors</h1>
            <p className="text-xs text-sidebar-text-muted">
              Connect external data sources to your knowledge base
            </p>
          </div>
        </div>

        {/* Tabs */}
        <div className="mt-4 flex gap-1">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`rounded-lg px-3 py-1.5 text-sm font-medium transition-colors ${
                activeTab === tab.id
                  ? "bg-accent text-white"
                  : "text-sidebar-text-muted hover:bg-sidebar-hover hover:text-main-text"
              }`}
            >
              {tab.label}
              {tab.count !== undefined && tab.count > 0 && (
                <span className="ml-1.5 rounded-full bg-white/20 px-1.5 py-0.5 text-[10px]">
                  {tab.count}
                </span>
              )}
            </button>
          ))}
        </div>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-y-auto p-6">
        {activeTab === "featured" && (
          <ConnectorCatalog
            instances={instances}
            onConnect={handleConnect}
            filterFeatured
          />
        )}
        {activeTab === "all" && (
          <ConnectorCatalog
            instances={instances}
            onConnect={handleConnect}
          />
        )}
        {activeTab === "connected" && (
          <ConnectedInstances
            instances={instances}
            onSyncLogs={(id) => setSyncLogInstanceId(id)}
            onConfigure={(inst) => {
              setConfigInstance(inst);
              setSetupConnectorId(inst.connector_id);
              setSetupInstance(inst);
            }}
            onRefresh={loadInstances}
          />
        )}
      </div>

      {/* Setup modal */}
      {setupConnectorId && (
        <ConnectorSetupModal
          connectorId={setupConnectorId}
          tenantId={tenantId}
          projectId={projectId}
          instance={setupInstance}
          onClose={() => {
            setSetupConnectorId(null);
            setSetupInstance(null);
            setConfigInstance(null);
          }}
          onComplete={loadInstances}
        />
      )}

      {/* Sync log drawer */}
      {syncLogInstanceId !== null && (
        <SyncLogDrawer
          instanceId={syncLogInstanceId}
          onClose={() => setSyncLogInstanceId(null)}
        />
      )}
    </div>
  );
}
