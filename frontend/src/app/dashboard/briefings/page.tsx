"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { CalendarClock, Play, Plus, Trash2, UserRound, X } from "lucide-react";
import { BriefingRunDetail } from "@/components/briefings/briefing-run-detail";
import { useDashboardBootstrap } from "@/hooks/use-dashboard-bootstrap";
import { useTenantContext } from "@/hooks/use-tenant-context";
import {
  createBriefing,
  deleteBriefing,
  fetchBriefingIdentities,
  fetchBriefingRuns,
  fetchBriefings,
  triggerBriefingRun,
  updateBriefing,
  upsertBriefingIdentities,
} from "@/lib/api-client";
import { formatBriefingSchedule, listCommonTimezones } from "@/lib/briefing-run";
import type {
  Briefing,
  BriefingRun,
  BriefingType,
  ExternalIdentity,
  ExternalIdentityProvider,
} from "@/types";

const TYPE_OPTIONS: Array<{ value: BriefingType; label: string }> = [
  { value: "morning_focus", label: "Morning Focus" },
  { value: "end_of_day", label: "End of Day" },
];

const PROVIDERS: ExternalIdentityProvider[] = ["jira", "github", "slack"];

const inputClasses =
  "w-full rounded-md border border-main-border bg-main-bg px-3 py-2 text-sm text-main-text outline-none focus:border-accent";

export default function BriefingsPage() {
  const { tenantId } = useTenantContext();
  const { projects } = useDashboardBootstrap();
  const [briefings, setBriefings] = useState<Briefing[]>([]);
  const [identities, setIdentities] = useState<ExternalIdentity[]>([]);
  const [selected, setSelected] = useState<Briefing | null>(null);
  const [runs, setRuns] = useState<BriefingRun[]>([]);
  const [showCreate, setShowCreate] = useState(false);
  const [showIdentities, setShowIdentities] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [briefingType, setBriefingType] = useState<BriefingType>("morning_focus");
  const [scheduleTime, setScheduleTime] = useState("08:00");
  const [timezone, setTimezone] = useState("Pacific/Auckland");
  const [selectedProjectIds, setSelectedProjectIds] = useState<number[]>([]);

  const [identityDraft, setIdentityDraft] = useState<Record<ExternalIdentityProvider, string>>({
    jira: "",
    github: "",
    slack: "",
  });

  const timezones = useMemo(() => listCommonTimezones(), []);
  const identityMissing = identities.length === 0;

  const loadBriefings = useCallback(async () => {
    if (!tenantId) return;
    try {
      const data = await fetchBriefings(tenantId);
      setBriefings(data);
      setError(null);
    } catch (err) {
      setBriefings([]);
      setError(err instanceof Error ? err.message : "Failed to load briefings");
    }
  }, [tenantId]);

  const loadIdentities = useCallback(async () => {
    if (!tenantId) return;
    try {
      const data = await fetchBriefingIdentities(tenantId);
      setIdentities(data);
      const next: Record<ExternalIdentityProvider, string> = { jira: "", github: "", slack: "" };
      for (const row of data) {
        if (row.provider === "jira" || row.provider === "github" || row.provider === "slack") {
          next[row.provider] = row.external_actor_id;
        }
      }
      setIdentityDraft(next);
    } catch (err) {
      setIdentities([]);
      setError(err instanceof Error ? err.message : "Failed to load identities");
    }
  }, [tenantId]);

  const loadRuns = useCallback(async () => {
    if (!selected) return;
    try {
      const items = await fetchBriefingRuns(selected.id);
      setRuns(items);
    } catch (err) {
      setRuns([]);
      setError(err instanceof Error ? err.message : "Failed to load runs");
    }
  }, [selected]);

  useEffect(() => {
    if (!tenantId) return;
    void loadBriefings();
    void loadIdentities();
  }, [tenantId, loadBriefings, loadIdentities]);

  useEffect(() => {
    if (!selected) return;
    void loadRuns();
    const timer = setInterval(() => {
      void loadRuns();
    }, 5000);
    return () => clearInterval(timer);
  }, [selected, loadRuns]);

  const toggleProject = (projectId: number) => {
    setSelectedProjectIds((prev) =>
      prev.includes(projectId) ? prev.filter((id) => id !== projectId) : [...prev, projectId]
    );
  };

  const handleCreate = async () => {
    if (!tenantId) return;
    if (!name.trim() || selectedProjectIds.length === 0) {
      setError("Name and at least one project are required");
      return;
    }
    setIsSaving(true);
    setError(null);
    try {
      await createBriefing({
        tenant_id: tenantId,
        name: name.trim(),
        briefing_type: briefingType,
        project_ids: selectedProjectIds,
        schedule_time: scheduleTime,
        timezone,
        enabled: true,
      });
      setShowCreate(false);
      setName("");
      setSelectedProjectIds([]);
      await loadBriefings();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create briefing");
    } finally {
      setIsSaving(false);
    }
  };

  const handleToggleEnabled = async (briefing: Briefing) => {
    await updateBriefing(briefing.id, { enabled: !briefing.enabled });
    await loadBriefings();
  };

  const handleDelete = async (briefingId: number) => {
    await deleteBriefing(briefingId);
    if (selected?.id === briefingId) setSelected(null);
    await loadBriefings();
  };

  const handleRunNow = async (briefing: Briefing) => {
    setError(null);
    try {
      await triggerBriefingRun(briefing.id);
      setSelected(briefing);
      await loadRuns();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to run briefing");
    }
  };

  const handleSaveIdentities = async () => {
    if (!tenantId) return;
    setIsSaving(true);
    setError(null);
    try {
      const identitiesPayload = PROVIDERS.filter((provider) => identityDraft[provider].trim()).map(
        (provider) => ({
          provider,
          external_actor_id: identityDraft[provider].trim(),
        })
      );
      const saved = await upsertBriefingIdentities({
        tenant_id: tenantId,
        identities: identitiesPayload,
      });
      setIdentities(saved);
      setShowIdentities(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save identities");
    } finally {
      setIsSaving(false);
    }
  };

  if (!tenantId) {
    return (
      <div className="flex h-full items-center justify-center text-main-text-muted">
        Select a tenant to manage briefings
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="flex items-center justify-between border-b border-main-border px-6 py-4">
        <div className="flex items-center gap-3">
          <CalendarClock className="text-accent" size={22} />
          <div>
            <h1 className="text-lg font-semibold text-main-text">Briefings</h1>
            <p className="text-sm text-main-text-muted">
              Scheduled Morning Focus and End-of-Day reviews with citations
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setShowIdentities(true)}
            className="inline-flex items-center gap-2 rounded-md border border-main-border px-3 py-2 text-sm text-main-text hover:bg-main-hover"
          >
            <UserRound size={16} />
            Identities
          </button>
          <button
            onClick={() => setShowCreate(true)}
            className="inline-flex items-center gap-2 rounded-md bg-accent px-3 py-2 text-sm font-medium text-white hover:opacity-90"
          >
            <Plus size={16} />
            New briefing
          </button>
        </div>
      </div>

      {error && (
        <div className="mx-6 mt-4 rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-300">
          {error}
        </div>
      )}

      {identityMissing && (
        <div className="mx-6 mt-4 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-200">
          Map your Jira / GitHub / Slack IDs before personal claims can be grounded. Open Identities
          to continue.
        </div>
      )}

      <div className="flex-1 overflow-y-auto p-6">
        {briefings.length === 0 ? (
          <div className="rounded-lg border border-dashed border-main-border p-8 text-center text-main-text-muted">
            No briefings yet. Create a Morning Focus or End-of-Day schedule.
          </div>
        ) : (
          <div className="space-y-3">
            {briefings.map((briefing) => (
              <div
                key={briefing.id}
                className="rounded-lg border border-main-border bg-main-surface p-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="font-medium text-main-text">{briefing.name}</div>
                    <div className="mt-1 text-sm text-main-text-muted">
                      {TYPE_OPTIONS.find((t) => t.value === briefing.briefing_type)?.label ||
                        briefing.briefing_type}{" "}
                      · {formatBriefingSchedule(briefing.schedule_time, briefing.timezone)}
                    </div>
                    <div className="mt-1 text-xs text-main-text-muted">
                      Projects: {briefing.project_ids.join(", ")}
                      {briefing.next_run_at
                        ? ` · Next: ${new Date(briefing.next_run_at).toLocaleString()}`
                        : ""}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <label className="flex items-center gap-2 text-xs text-main-text-muted">
                      <input
                        type="checkbox"
                        checked={briefing.enabled}
                        onChange={() => void handleToggleEnabled(briefing)}
                      />
                      Enabled
                    </label>
                    <button
                      onClick={() => void handleRunNow(briefing)}
                      className="inline-flex items-center gap-1 rounded-md border border-main-border px-2 py-1 text-xs hover:bg-main-hover"
                    >
                      <Play size={14} />
                      Run now
                    </button>
                    <button
                      onClick={() => setSelected(briefing)}
                      className="rounded-md border border-main-border px-2 py-1 text-xs hover:bg-main-hover"
                    >
                      Runs
                    </button>
                    <button
                      onClick={() => void handleDelete(briefing.id)}
                      className="rounded-md border border-main-border p-1 text-red-300 hover:bg-main-hover"
                      title="Delete"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {showCreate && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-lg rounded-lg border border-main-border bg-main-surface p-5">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-base font-semibold text-main-text">New briefing</h2>
              <button onClick={() => setShowCreate(false)}>
                <X size={18} />
              </button>
            </div>
            <div className="space-y-3">
              <div>
                <label className="mb-1 block text-xs text-main-text-muted">Name</label>
                <input className={inputClasses} value={name} onChange={(e) => setName(e.target.value)} />
              </div>
              <div>
                <label className="mb-1 block text-xs text-main-text-muted">Template</label>
                <select
                  className={inputClasses}
                  value={briefingType}
                  onChange={(e) => setBriefingType(e.target.value as BriefingType)}
                >
                  {TYPE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs text-main-text-muted">Time</label>
                  <input
                    type="time"
                    className={inputClasses}
                    value={scheduleTime}
                    onChange={(e) => setScheduleTime(e.target.value)}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-main-text-muted">Timezone</label>
                  <select
                    className={inputClasses}
                    value={timezone}
                    onChange={(e) => setTimezone(e.target.value)}
                  >
                    {timezones.map((tz) => (
                      <option key={tz} value={tz}>
                        {tz}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div>
                <label className="mb-1 block text-xs text-main-text-muted">Projects</label>
                <div className="max-h-40 space-y-1 overflow-y-auto rounded-md border border-main-border p-2">
                  {projects.length === 0 && (
                    <div className="text-xs text-main-text-muted">No projects in this tenant</div>
                  )}
                  {projects.map((project) => (
                    <label key={project.id} className="flex items-center gap-2 text-sm text-main-text">
                      <input
                        type="checkbox"
                        checked={selectedProjectIds.includes(project.id)}
                        onChange={() => toggleProject(project.id)}
                      />
                      {project.name}
                    </label>
                  ))}
                </div>
              </div>
              <button
                disabled={isSaving}
                onClick={() => void handleCreate()}
                className="w-full rounded-md bg-accent px-3 py-2 text-sm font-medium text-white disabled:opacity-60"
              >
                {isSaving ? "Saving…" : "Create briefing"}
              </button>
            </div>
          </div>
        </div>
      )}

      {showIdentities && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-md rounded-lg border border-main-border bg-main-surface p-5">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-base font-semibold text-main-text">External identities</h2>
              <button onClick={() => setShowIdentities(false)}>
                <X size={18} />
              </button>
            </div>
            <p className="mb-3 text-xs text-main-text-muted">
              Bind your provider actor IDs so briefings can attribute personal activity.
            </p>
            <div className="space-y-3">
              {PROVIDERS.map((provider) => (
                <div key={provider}>
                  <label className="mb-1 block text-xs uppercase text-main-text-muted">
                    {provider}
                  </label>
                  <input
                    className={inputClasses}
                    placeholder={
                      provider === "github"
                        ? "GitHub login"
                        : provider === "jira"
                          ? "Jira accountId"
                          : "Slack user ID"
                    }
                    value={identityDraft[provider]}
                    onChange={(e) =>
                      setIdentityDraft((prev) => ({ ...prev, [provider]: e.target.value }))
                    }
                  />
                </div>
              ))}
              <button
                disabled={isSaving}
                onClick={() => void handleSaveIdentities()}
                className="w-full rounded-md bg-accent px-3 py-2 text-sm font-medium text-white disabled:opacity-60"
              >
                {isSaving ? "Saving…" : "Save identities"}
              </button>
            </div>
          </div>
        </div>
      )}

      {selected && (
        <div className="fixed inset-y-0 right-0 z-30 w-full max-w-xl overflow-y-auto border-l border-main-border bg-main-surface p-5 shadow-xl">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h2 className="text-base font-semibold text-main-text">{selected.name} runs</h2>
              <p className="text-xs text-main-text-muted">Polling every 5s while open</p>
            </div>
            <button onClick={() => setSelected(null)}>
              <X size={18} />
            </button>
          </div>
          {runs.length === 0 ? (
            <div className="text-sm text-main-text-muted">No runs yet. Use Run now.</div>
          ) : (
            <div className="space-y-6">
              {runs.map((run) => (
                <div key={run.id} className="rounded-md border border-main-border p-3">
                  <BriefingRunDetail run={run} />
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
