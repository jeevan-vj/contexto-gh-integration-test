"use client";

import { Plus, Check, Clock } from "lucide-react";
import type { ConnectorCatalogItem } from "@/types";
import { ConnectorIcon } from "./connector-icons";

interface ConnectorCardProps {
  connector: ConnectorCatalogItem;
  isConnected: boolean;
  onConnect: (connectorId: string) => void;
}

export function ConnectorCard({ connector, isConnected, onConnect }: ConnectorCardProps) {
  const implemented = connector.implemented !== false;

  return (
    <div className="flex items-center justify-between rounded-xl border border-input-border bg-input-bg p-4 transition-colors hover:border-accent/50">
      <div className="flex items-center gap-3 min-w-0">
        <ConnectorIcon icon={connector.icon} />
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-main-text truncate">{connector.name}</h3>
          <p className="text-xs text-sidebar-text-muted truncate">{connector.description}</p>
        </div>
      </div>
      {implemented ? (
        <button
          onClick={() => onConnect(connector.id)}
          disabled={isConnected}
          className={`ml-3 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border transition-colors ${
            isConnected
              ? "border-green-600 bg-green-600/10 text-green-400 cursor-default"
              : "border-input-border bg-transparent text-sidebar-text-muted hover:border-accent hover:text-accent"
          }`}
          title={isConnected ? "Connected" : "Connect"}
        >
          {isConnected ? <Check size={16} /> : <Plus size={16} />}
        </button>
      ) : (
        <span
          className="ml-3 flex items-center gap-1 rounded-lg border border-input-border px-2 py-1 text-[10px] text-sidebar-text-muted"
          title="Coming soon"
        >
          <Clock size={12} />
          Coming soon
        </span>
      )}
    </div>
  );
}
