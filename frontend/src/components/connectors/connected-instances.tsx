"use client";

import type { ConnectorInstance } from "@/types";
import { InstanceRow } from "./instance-row";

interface ConnectedInstancesProps {
  instances: ConnectorInstance[];
  onSyncLogs: (instanceId: number) => void;
  onConfigure: (instance: ConnectorInstance) => void;
  onRefresh: () => void;
}

export function ConnectedInstances({ instances, onSyncLogs, onConfigure, onRefresh }: ConnectedInstancesProps) {
  if (instances.length === 0) {
    return (
      <p className="py-12 text-center text-sm text-sidebar-text-muted">
        No connected sources yet. Browse the catalog to add one.
      </p>
    );
  }

  return (
    <div className="space-y-3">
      {instances.map((inst) => (
        <InstanceRow
          key={inst.id}
          instance={inst}
          onSyncLogs={onSyncLogs}
          onConfigure={onConfigure}
          onRefresh={onRefresh}
        />
      ))}
    </div>
  );
}
