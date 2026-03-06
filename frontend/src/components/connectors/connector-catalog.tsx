"use client";

import { useState, useEffect } from "react";
import { Search } from "lucide-react";
import type { ConnectorCatalogItem, ConnectorInstance } from "@/types";
import { fetchConnectorCatalog } from "@/lib/api-client";
import { ConnectorCard } from "./connector-card";
import { CategoryFilter } from "./category-filter";

interface ConnectorCatalogProps {
  instances: ConnectorInstance[];
  onConnect: (connectorId: string) => void;
  filterFeatured?: boolean;
}

export function ConnectorCatalog({ instances, onConnect, filterFeatured }: ConnectorCatalogProps) {
  const [catalog, setCatalog] = useState<ConnectorCatalogItem[]>([]);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    fetchConnectorCatalog(category || undefined, search || undefined)
      .then(setCatalog)
      .catch(() => setCatalog([]))
      .finally(() => setLoading(false));
  }, [category, search]);

  const connectedIds = new Set(instances.map((i) => i.connector_id));

  const displayed = filterFeatured
    ? catalog.filter((c) => c.is_featured)
    : catalog;

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative flex-1 max-w-sm">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-sidebar-text-muted" />
          <input
            type="text"
            placeholder="Search connectors..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full rounded-lg border border-input-border bg-input-bg py-2 pl-9 pr-3 text-sm text-main-text placeholder:text-sidebar-text-muted focus:border-accent focus:outline-none"
          />
        </div>
        <CategoryFilter selected={category} onSelect={setCategory} />
      </div>

      {loading ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-20 animate-pulse rounded-xl border border-input-border bg-input-bg" />
          ))}
        </div>
      ) : displayed.length === 0 ? (
        <p className="py-8 text-center text-sm text-sidebar-text-muted">No connectors found.</p>
      ) : (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {displayed.map((connector) => (
            <ConnectorCard
              key={connector.id}
              connector={connector}
              isConnected={connectedIds.has(connector.id)}
              onConnect={onConnect}
            />
          ))}
        </div>
      )}
    </div>
  );
}
