"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Bot, Play, Plus, Trash2, X } from "lucide-react";
import { useTenantContext } from "@/hooks/use-tenant-context";
import {
  createAutomation,
  deleteAutomation,
  fetchAutomationEventCatalog,
  fetchAutomationRuns,
  fetchAutomations,
  fetchConnectorInstances,
  updateAutomation,
} from "@/lib/api-client";
import type { AgentMode, Automation, AutomationRun, ConnectorInstance } from "@/types";

const MODE_OPTIONS: Array<{ value: AgentMode; label: string }> = [
  { value: "pipeline", label: "Pipeline" },
  { value: "research", label: "Research" },
  { value: "triage", label: "Triage" },
  { value: "root_cause", label: "Root cause" },
  { value: "fix_plan", label: "Fix plan" },
  { value: "knowledge_gap", label: "Knowledge gap" },
  { value: "policy_compliance", label: "Policy compliance" },
  { value: "incident_commander", label: "Incident commander" },
  { value: "onboarding_tutor", label: "Onboarding tutor" },
];

type LatestRunIndex = Record<number, AutomationRun | null>;

function runPreview(run: AutomationRun): string {
  const output = run.output ?? {};
  const finalAnswer = output.final_answer as Record<string, unknown> | undefined;
  const answer = typeof finalAnswer?.answer === "string" ? finalAnswer.answer : "";
  if (answer) return answer;
  return run.error_message || "No output captured";
}

export default function AutomationsPage() {
  const { tenantId } = useTenantContext();
  const [automations, setAutomations] = useState<Automation[]>([]);
  const [connectorInstances, setConnectorInstances] = useState<ConnectorInstance[]>([]);
  const [eventCatalog, setEventCatalog] = useState<Record<string, string[]>>({});
  const [latestRuns, setLatestRuns] = useState<LatestRunIndex>({});
  const [selectedAutomation, setSelectedAutomation] = useState<Automation | null>(null);
  const [runs, setRuns] = useState<AutomationRun[]>([]);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [connectorInstanceId, setConnectorInstanceId] = useState<number | null>(null);
  const [eventType, setEventType] = useState("");
  const [actionFilter, setActionFilter] = useState("opened");
  const [agentMode, setAgentMode] = useState<AgentMode>("triage");

  const selectedConnector = useMemo(
    () => connectorInstances.find((instance) => instance.id === connectorInstanceId) || null,
    [connectorInstances, connectorInstanceId]
  );
  const availableEvents = useMemo(() => {
    if (!selectedConnector) return [];
    return eventCatalog[selectedConnector.connector_id] || [];
  }, [eventCatalog, selectedConnector]);

  const loadAutomations = useCallback(async () => {
    if (!tenantId) return;
    const data = await fetchAutomations(tenantId);
    setAutomations(data);
    const runResults = await Promise.all(
      data.map(async (automation) => {
        try {
          const automationRuns = await fetchAutomationRuns(automation.id);
          return [automation.id, automationRuns[0] ?? null] as const;
        } catch {
          return [automation.id, null] as const;
        }
      })
    );
    setLatestRuns(Object.fromEntries(runResults));
  }, [tenantId]);

  const loadConnectors = useCallback(async () => {
    if (!tenantId) return;
    const instances = await fetchConnectorInstances(tenantId);
    setConnectorInstances(instances);
  }, [tenantId]);

  const loadCatalog = useCallback(async () => {
    const catalog = await fetchAutomationEventCatalog();
    setEventCatalog(catalog);
  }, []);

  const loadRunsForSelected = useCallback(async () => {
    if (!selectedAutomation) return;
    const items = await fetchAutomationRuns(selectedAutomation.id);
    setRuns(items);
  }, [selectedAutomation]);

  useEffect(() => {
    if (!tenantId) return;
    void loadAutomations();
    void loadConnectors();
    void loadCatalog();
  }, [tenantId, loadAutomations, loadCatalog, loadConnectors]);

  useEffect(() => {
    if (!selectedAutomation) return;
    void loadRunsForSelected();
    const timer = setInterval(() => {
      void loadRunsForSelected();
    }, 5000);
    return () => clearInterval(timer);
  }, [selectedAutomation, loadRunsForSelected]);

  useEffect(() => {
    if (!availableEvents.length) {
      setEventType("");
      return;
    }
    setEventType((previous) => (availableEvents.includes(previous) ? previous : availableEvents[0]));
  }, [availableEvents]);

  async function handleCreateAutomation() {
    if (!tenantId || !connectorInstanceId || !eventType || !name.trim()) return;
    try {
      setIsSaving(true);
      setError(null);
      await createAutomation({
        tenant_id: tenantId,
        connector_instance_id: connectorInstanceId,
        name: name.trim(),
        event_type: eventType,
        event_filter: actionFilter.trim() ? { action: actionFilter.trim() } : {},
        agent_mode: agentMode,
        enabled: true,
      });
      setShowCreateModal(false);
      setName("");
      setActionFilter("opened");
      setAgentMode("triage");
      await loadAutomations();
    } catch (createError) {
      setError(createError instanceof Error ? createError.message : "Failed to create automation");
    } finally {
      setIsSaving(false);
    }
  }

  async function handleToggleEnabled(automation: Automation) {
    await updateAutomation(automation.id, { enabled: !automation.enabled });
    await loadAutomations();
  }

  async function handleDeleteAutomation(automation: Automation) {
    const confirmed = window.confirm(`Delete automation "${automation.name}"?`);
    if (!confirmed) return;
    await deleteAutomation(automation.id);
    if (selectedAutomation?.id === automation.id) {
      setSelectedAutomation(null);
      setRuns([]);
    }
    await loadAutomations();
  }

  if (!tenantId) {
    return (
      <div className="flex h-full items-center justify-center">
        <p className="text-sm text-sidebar-text-muted">Select a tenant to manage automations.</p>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-input-border px-6 py-5">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent/10 text-accent">
              <Bot size={20} />
            </div>
            <div>
              <h1 className="text-lg font-semibold">Automations</h1>
              <p className="text-xs text-sidebar-text-muted">
                Run agent modes automatically on connector events
              </p>
            </div>
          </div>
          <button
            onClick={() => setShowCreateModal(true)}
            className="inline-flex items-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-medium text-white hover:opacity-90"
          >
            <Plus size={16} />
            New automation
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-6">
        {automations.length === 0 ? (
          <div className="rounded-xl border border-dashed border-input-border p-8 text-center text-sm text-sidebar-text-muted">
            No automations yet. Create your first rule to run an agent on GitHub issue events.
          </div>
        ) : (
          <div className="space-y-3">
            {automations.map((automation) => {
              const connector = connectorInstances.find((instance) => instance.id === automation.connector_instance_id);
              const latestRun = latestRuns[automation.id];
              return (
                <div
                  key={automation.id}
                  className="rounded-xl border border-input-border bg-sidebar-bg p-4 shadow-sm"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-1">
                      <p className="text-sm font-semibold">{automation.name}</p>
                      <p className="text-xs text-sidebar-text-muted">
                        {connector?.display_name || "Unknown connector"} • {automation.event_type} • {automation.agent_mode}
                      </p>
                      <p className="text-xs text-sidebar-text-muted">
                        Filter: action=
                        {typeof automation.event_filter?.action === "string"
                          ? automation.event_filter.action
                          : "any"}
                      </p>
                      <p className="text-xs text-sidebar-text-muted">
                        Latest run: {latestRun ? `${latestRun.status} at ${new Date(latestRun.started_at).toLocaleString()}` : "none"}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        onClick={() => handleToggleEnabled(automation)}
                        className={`rounded-md px-2.5 py-1.5 text-xs font-medium ${
                          automation.enabled
                            ? "bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/20"
                            : "bg-gray-500/20 text-sidebar-text-muted hover:bg-gray-500/30"
                        }`}
                      >
                        {automation.enabled ? "Enabled" : "Disabled"}
                      </button>
                      <button
                        onClick={() => setSelectedAutomation(automation)}
                        className="inline-flex items-center gap-1 rounded-md border border-input-border px-2.5 py-1.5 text-xs hover:bg-sidebar-hover"
                      >
                        <Play size={14} />
                        Runs
                      </button>
                      <button
                        onClick={() => handleDeleteAutomation(automation)}
                        className="inline-flex items-center gap-1 rounded-md border border-red-500/40 px-2.5 py-1.5 text-xs text-red-300 hover:bg-red-500/10"
                      >
                        <Trash2 size={14} />
                        Delete
                      </button>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-lg rounded-xl border border-input-border bg-main-bg p-5">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-base font-semibold">Create automation</h2>
              <button
                onClick={() => setShowCreateModal(false)}
                className="rounded-md p-1 text-sidebar-text-muted hover:bg-sidebar-hover"
              >
                <X size={16} />
              </button>
            </div>

            <div className="space-y-3">
              <label className="block text-xs text-sidebar-text-muted">
                Name
                <input
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  className="mt-1 w-full rounded-md border border-input-border bg-sidebar-bg px-3 py-2 text-sm"
                  placeholder="GitHub issue triage"
                />
              </label>

              <label className="block text-xs text-sidebar-text-muted">
                Connector instance
                <select
                  value={connectorInstanceId ?? ""}
                  onChange={(event) =>
                    setConnectorInstanceId(event.target.value ? Number(event.target.value) : null)
                  }
                  className="mt-1 w-full rounded-md border border-input-border bg-sidebar-bg px-3 py-2 text-sm"
                >
                  <option value="">Select connector instance</option>
                  {connectorInstances.map((instance) => (
                    <option key={instance.id} value={instance.id}>
                      {instance.display_name} ({instance.connector_id})
                    </option>
                  ))}
                </select>
              </label>

              <label className="block text-xs text-sidebar-text-muted">
                Event type
                <select
                  value={eventType}
                  onChange={(event) => setEventType(event.target.value)}
                  className="mt-1 w-full rounded-md border border-input-border bg-sidebar-bg px-3 py-2 text-sm"
                  disabled={!selectedConnector}
                >
                  {!selectedConnector && <option value="">Select connector first</option>}
                  {availableEvents.map((event) => (
                    <option key={event} value={event}>
                      {event}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block text-xs text-sidebar-text-muted">
                Event action filter
                <input
                  value={actionFilter}
                  onChange={(event) => setActionFilter(event.target.value)}
                  className="mt-1 w-full rounded-md border border-input-border bg-sidebar-bg px-3 py-2 text-sm"
                  placeholder="opened"
                />
              </label>

              <label className="block text-xs text-sidebar-text-muted">
                Agent mode
                <select
                  value={agentMode}
                  onChange={(event) => setAgentMode(event.target.value as AgentMode)}
                  className="mt-1 w-full rounded-md border border-input-border bg-sidebar-bg px-3 py-2 text-sm"
                >
                  {MODE_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            {error && <p className="mt-3 text-xs text-red-300">{error}</p>}

            <div className="mt-5 flex justify-end gap-2">
              <button
                onClick={() => setShowCreateModal(false)}
                className="rounded-md border border-input-border px-3 py-2 text-sm hover:bg-sidebar-hover"
              >
                Cancel
              </button>
              <button
                onClick={handleCreateAutomation}
                disabled={isSaving || !name.trim() || !connectorInstanceId || !eventType}
                className="rounded-md bg-accent px-3 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isSaving ? "Saving..." : "Create"}
              </button>
            </div>
          </div>
        </div>
      )}

      {selectedAutomation && (
        <div className="fixed inset-y-0 right-0 z-40 w-full max-w-xl border-l border-input-border bg-main-bg shadow-2xl">
          <div className="flex items-center justify-between border-b border-input-border px-4 py-3">
            <div>
              <h3 className="text-sm font-semibold">{selectedAutomation.name} runs</h3>
              <p className="text-xs text-sidebar-text-muted">
                {selectedAutomation.event_type} → {selectedAutomation.agent_mode}
              </p>
            </div>
            <button
              onClick={() => setSelectedAutomation(null)}
              className="rounded-md p-1 text-sidebar-text-muted hover:bg-sidebar-hover"
            >
              <X size={16} />
            </button>
          </div>
          <div className="h-[calc(100%-56px)] overflow-y-auto p-4">
            {runs.length === 0 ? (
              <p className="text-sm text-sidebar-text-muted">No runs yet.</p>
            ) : (
              <div className="space-y-3">
                {runs.map((run) => (
                  <div key={run.id} className="rounded-lg border border-input-border bg-sidebar-bg p-3">
                    <div className="mb-1 flex items-center justify-between gap-2">
                      <span className="text-xs font-medium">
                        {run.status.toUpperCase()} • {new Date(run.started_at).toLocaleString()}
                      </span>
                    </div>
                    <p className="mb-2 text-xs text-sidebar-text-muted">{run.trigger_summary}</p>
                    <p className="line-clamp-4 text-xs leading-relaxed text-main-text/90">{runPreview(run)}</p>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

