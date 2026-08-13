"use client";

import { useState, useEffect } from "react";
import { X, ExternalLink, Loader2, Check } from "lucide-react";
import type {
  ConnectorInstance,
  ConfluenceSpace,
  GitHubRepo,
  JiraProject,
  OneNoteSection,
  SlackChannel,
  TeamsChannel,
} from "@/types";
import {
  createConnectorInstance,
  getConnectorOAuthUrl,
  fetchGitHubRepos,
  fetchSlackChannels,
  fetchConfluenceSpaces,
  fetchJiraProjects,
  fetchTeamsChannels,
  fetchOneNoteSections,
  updateConnectorInstance,
  triggerConnectorSync,
} from "@/lib/api-client";
import {
  oneNoteSectionKey,
  teamsChannelKey,
  toOneNoteSectionsConfig,
  toTeamsChannelsConfig,
} from "@/lib/m365-connector-config";
import { ConnectorIcon } from "./connector-icons";

const CONNECTOR_LABELS: Record<string, { title: string; desc: string }> = {
  github: { title: "Connect GitHub", desc: "Sync repos, issues, PRs, and more into your knowledge base" },
  slack: { title: "Connect Slack", desc: "Sync channel messages and threads into your knowledge base" },
  confluence: { title: "Connect Confluence", desc: "Sync pages and spaces from Confluence" },
  jira: { title: "Connect Jira", desc: "Sync issues and project boards from Jira" },
  azure_devops: {
    title: "Connect Azure DevOps",
    desc: "Sync work items, wiki pages, and repositories",
  },
  sharepoint: {
    title: "Connect SharePoint",
    desc: "Sync SharePoint sites and document libraries",
  },
  teams: {
    title: "Connect Microsoft Teams",
    desc: "Sync channel threads into your knowledge base for incident memory",
  },
  onenote: {
    title: "Connect OneNote",
    desc: "Sync notebook sections into your knowledge base",
  },
};

const ALL_SOURCE_TYPES = [
  { id: "repository", label: "Source Code" },
  { id: "issues", label: "Issues" },
  { id: "pull_requests", label: "Pull Requests" },
  { id: "wiki", label: "Wiki" },
  { id: "discussions", label: "Discussions" },
  { id: "readme", label: "README / Docs" },
];

interface SetupModalProps {
  connectorId: string;
  tenantId: number;
  projectId: number | null;
  instance?: ConnectorInstance | null;
  onClose: () => void;
  onComplete: () => void;
}

export function ConnectorSetupModal({
  connectorId,
  tenantId,
  projectId,
  instance,
  onClose,
  onComplete,
}: SetupModalProps) {
  const labels = CONNECTOR_LABELS[connectorId] || { title: `Connect ${connectorId}`, desc: "" };

  if (connectorId === "github") {
    return (
      <GitHubSetupModal
        connectorId={connectorId}
        tenantId={tenantId}
        projectId={projectId}
        instance={instance}
        labels={labels}
        onClose={onClose}
        onComplete={onComplete}
      />
    );
  }
  if (connectorId === "slack") {
    return (
      <SlackSetupModal
        connectorId={connectorId}
        tenantId={tenantId}
        projectId={projectId}
        instance={instance}
        labels={labels}
        onClose={onClose}
        onComplete={onComplete}
      />
    );
  }
  if (connectorId === "confluence") {
    return (
      <ConfluenceSetupModal
        connectorId={connectorId}
        tenantId={tenantId}
        projectId={projectId}
        instance={instance}
        labels={labels}
        onClose={onClose}
        onComplete={onComplete}
      />
    );
  }
  if (connectorId === "jira") {
    return (
      <JiraSetupModal
        connectorId={connectorId}
        tenantId={tenantId}
        projectId={projectId}
        instance={instance}
        labels={labels}
        onClose={onClose}
        onComplete={onComplete}
      />
    );
  }
  if (connectorId === "azure_devops") {
    return (
      <AzureDevOpsSetupModal
        connectorId={connectorId}
        tenantId={tenantId}
        projectId={projectId}
        instance={instance}
        labels={labels}
        onClose={onClose}
        onComplete={onComplete}
      />
    );
  }
  if (connectorId === "sharepoint") {
    return (
      <SharePointSetupModal
        connectorId={connectorId}
        tenantId={tenantId}
        projectId={projectId}
        instance={instance}
        labels={labels}
        onClose={onClose}
        onComplete={onComplete}
      />
    );
  }
  if (connectorId === "teams") {
    return (
      <TeamsSetupModal
        connectorId={connectorId}
        tenantId={tenantId}
        projectId={projectId}
        instance={instance}
        labels={labels}
        onClose={onClose}
        onComplete={onComplete}
      />
    );
  }
  if (connectorId === "onenote") {
    return (
      <OneNoteSetupModal
        connectorId={connectorId}
        tenantId={tenantId}
        projectId={projectId}
        instance={instance}
        labels={labels}
        onClose={onClose}
        onComplete={onComplete}
      />
    );
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="relative w-full max-w-lg rounded-2xl border border-input-border bg-main-bg p-6 shadow-2xl">
        <p className="text-sm text-sidebar-text-muted">Connector setup not available for {connectorId}.</p>
        <button onClick={onClose} className="mt-4 rounded-lg bg-accent px-4 py-2 text-sm text-white">
          Close
        </button>
      </div>
    </div>
  );
}

function BaseModalFrame({
  connectorId,
  labels,
  stepCount,
  currentStepIndex,
  onClose,
  children,
}: {
  connectorId: string;
  labels: { title: string; desc: string };
  stepCount: number;
  currentStepIndex: number;
  onClose: () => void;
  children: React.ReactNode;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="relative w-full max-w-lg rounded-2xl border border-input-border bg-main-bg p-6 shadow-2xl">
        <button
          onClick={onClose}
          className="absolute right-4 top-4 rounded-lg p-1 text-sidebar-text-muted hover:bg-sidebar-hover hover:text-main-text"
        >
          <X size={20} />
        </button>
        <div className="mb-6 flex items-center gap-3">
          <ConnectorIcon icon={connectorId} size="lg" />
          <div>
            <h2 className="text-lg font-semibold">{labels.title}</h2>
            <p className="text-xs text-sidebar-text-muted">{labels.desc}</p>
          </div>
        </div>
        {stepCount > 1 && (
          <div className="mb-6 flex gap-2">
            {Array.from({ length: stepCount }).map((_, i) => (
              <div
                key={i}
                className={`h-1 flex-1 rounded-full ${i <= currentStepIndex ? "bg-accent" : "bg-input-border"}`}
              />
            ))}
          </div>
        )}
        {children}
      </div>
    </div>
  );
}

function GitHubSetupModal({
  connectorId,
  tenantId,
  projectId,
  instance,
  labels,
  onClose,
  onComplete,
}: SetupModalProps & { labels: { title: string; desc: string } }) {
  type Step = "connect" | "select_repos" | "configure" | "done";
  const [step, setStep] = useState<Step>(instance ? "select_repos" : "connect");
  const [repos, setRepos] = useState<GitHubRepo[]>([]);
  const [selectedRepos, setSelectedRepos] = useState<string[]>(
    (instance?.config?.repos as string[]) || []
  );
  const [selectedSources, setSelectedSources] = useState<string[]>(
    (instance?.config?.source_types as string[]) || ALL_SOURCE_TYPES.map((s) => s.id)
  );
  const [loading, setLoading] = useState(false);
  const [reposLoading, setReposLoading] = useState(false);

  useEffect(() => {
    if (instance && step === "select_repos") loadRepos();
  }, [instance, step]);

  async function loadRepos() {
    if (!instance) return;
    setReposLoading(true);
    try {
      const data = await fetchGitHubRepos(instance.id);
      setRepos(data);
    } catch {
      setRepos([]);
    } finally {
      setReposLoading(false);
    }
  }

  async function handleOAuth() {
    setLoading(true);
    try {
      const { authorize_url } = await getConnectorOAuthUrl(connectorId, tenantId, projectId);
      window.location.href = authorize_url;
    } catch {
      setLoading(false);
    }
  }

  async function handleSave() {
    if (!instance) return;
    setLoading(true);
    try {
      await updateConnectorInstance(instance.id, {
        repos: selectedRepos,
        source_types: selectedSources,
      });
      await triggerConnectorSync(instance.id);
      setStep("done");
    } catch {
      // stay on page
    } finally {
      setLoading(false);
    }
  }

  const steps: Step[] = ["connect", "select_repos", "configure", "done"];
  const stepIndex = steps.indexOf(step);

  if (step === "done") {
    return (
      <BaseModalFrame
        connectorId={connectorId}
        labels={labels}
        stepCount={4}
        currentStepIndex={3}
        onClose={onClose}
      >
        <div className="space-y-4 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-green-600/20">
            <Check size={24} className="text-green-400" />
          </div>
          <h3 className="text-base font-semibold">Connected!</h3>
          <p className="text-sm text-sidebar-text-muted">
            Syncing {selectedRepos.length} {selectedRepos.length === 1 ? "repository" : "repositories"}.
            You can track progress in the Connected tab.
          </p>
          <button
            onClick={() => {
              onComplete();
              onClose();
            }}
            className="rounded-lg bg-accent px-6 py-2 text-sm font-medium text-white hover:bg-accent-hover"
          >
            Done
          </button>
        </div>
      </BaseModalFrame>
    );
  }

  return (
    <BaseModalFrame
      connectorId={connectorId}
      labels={labels}
      stepCount={4}
      currentStepIndex={stepIndex}
      onClose={onClose}
    >
      {step === "connect" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">
            Authorize Contexto to access your GitHub repositories. We&apos;ll redirect you to GitHub for authentication.
          </p>
          <button
            onClick={handleOAuth}
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent py-2.5 text-sm font-medium text-white transition-colors hover:bg-accent-hover disabled:opacity-50"
          >
            {loading ? <Loader2 size={16} className="animate-spin" /> : <ExternalLink size={16} />}
            Connect with GitHub
          </button>
        </div>
      )}
      {step === "select_repos" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">Select which repositories to sync:</p>
          {reposLoading ? (
            <div className="flex justify-center py-8">
              <Loader2 size={20} className="animate-spin text-accent" />
            </div>
          ) : (
            <div className="max-h-60 space-y-1.5 overflow-y-auto pr-1">
              {repos.map((repo) => (
                <label
                  key={repo.full_name}
                  className="flex cursor-pointer items-center gap-3 rounded-lg border border-input-border p-3 transition-colors hover:border-accent/50"
                >
                  <input
                    type="checkbox"
                    checked={selectedRepos.includes(repo.full_name)}
                    onChange={() =>
                      setSelectedRepos((p) =>
                        p.includes(repo.full_name) ? p.filter((r) => r !== repo.full_name) : [...p, repo.full_name]
                      )
                    }
                    className="h-4 w-4 rounded border-input-border accent-accent"
                  />
                  <div className="min-w-0 flex-1">
                    <span className="text-sm font-medium">{repo.full_name}</span>
                    {repo.description && (
                      <p className="truncate text-xs text-sidebar-text-muted">{repo.description}</p>
                    )}
                  </div>
                  {repo.private && (
                    <span className="rounded bg-yellow-600/20 px-1.5 py-0.5 text-[10px] font-medium text-yellow-400">
                      Private
                    </span>
                  )}
                </label>
              ))}
              {repos.length === 0 && (
                <p className="py-4 text-center text-sm text-sidebar-text-muted">No repositories found.</p>
              )}
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button onClick={onClose} className="rounded-lg border border-input-border px-4 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover">
              Cancel
            </button>
            <button
              onClick={() => setStep("configure")}
              disabled={selectedRepos.length === 0}
              className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              Next
            </button>
          </div>
        </div>
      )}
      {step === "configure" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">Choose what to sync from your repositories:</p>
          <div className="space-y-2">
            {ALL_SOURCE_TYPES.map((st) => (
              <label
                key={st.id}
                className="flex cursor-pointer items-center gap-3 rounded-lg border border-input-border p-3 transition-colors hover:border-accent/50"
              >
                <input
                  type="checkbox"
                  checked={selectedSources.includes(st.id)}
                  onChange={() =>
                    setSelectedSources((p) =>
                      p.includes(st.id) ? p.filter((s) => s !== st.id) : [...p, st.id]
                    )
                  }
                  className="h-4 w-4 rounded border-input-border accent-accent"
                />
                <span className="text-sm">{st.label}</span>
              </label>
            ))}
          </div>
          <div className="flex justify-between">
            <button
              onClick={() => setStep("select_repos")}
              className="rounded-lg border border-input-border px-4 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover"
            >
              Back
            </button>
            <button
              onClick={handleSave}
              disabled={loading || selectedSources.length === 0}
              className="flex items-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {loading && <Loader2 size={14} className="animate-spin" />}
              Save &amp; Start Sync
            </button>
          </div>
        </div>
      )}
    </BaseModalFrame>
  );
}

function SlackSetupModal({
  connectorId,
  tenantId,
  projectId,
  instance,
  labels,
  onClose,
  onComplete,
}: SetupModalProps & { labels: { title: string; desc: string } }) {
  type Step = "connect" | "select_channels" | "done";
  const [step, setStep] = useState<Step>(instance ? "select_channels" : "connect");
  const [channels, setChannels] = useState<SlackChannel[]>([]);
  const [selectedChannels, setSelectedChannels] = useState<string[]>(
    (instance?.config?.channels as string[]) || []
  );
  const [loading, setLoading] = useState(false);
  const [channelsLoading, setChannelsLoading] = useState(false);

  useEffect(() => {
    if (instance && step === "select_channels") loadChannels();
  }, [instance, step]);

  async function loadChannels() {
    if (!instance) return;
    setChannelsLoading(true);
    try {
      const data = await fetchSlackChannels(instance.id);
      setChannels(data);
    } catch {
      setChannels([]);
    } finally {
      setChannelsLoading(false);
    }
  }

  async function handleOAuth() {
    setLoading(true);
    try {
      const { authorize_url } = await getConnectorOAuthUrl(connectorId, tenantId, projectId);
      window.location.href = authorize_url;
    } catch {
      setLoading(false);
    }
  }

  async function handleSave() {
    if (!instance) return;
    setLoading(true);
    try {
      await updateConnectorInstance(instance.id, { channels: selectedChannels });
      await triggerConnectorSync(instance.id);
      setStep("done");
    } catch {
      // stay on page
    } finally {
      setLoading(false);
    }
  }

  const steps: Step[] = ["connect", "select_channels", "done"];
  const stepIndex = steps.indexOf(step);

  if (step === "done") {
    return (
      <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={3} currentStepIndex={2} onClose={onClose}>
        <div className="space-y-4 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-green-600/20">
            <Check size={24} className="text-green-400" />
          </div>
          <h3 className="text-base font-semibold">Connected!</h3>
          <p className="text-sm text-sidebar-text-muted">
            Syncing {selectedChannels.length} {selectedChannels.length === 1 ? "channel" : "channels"}.
            You can track progress in the Connected tab.
          </p>
          <button
            onClick={() => {
              onComplete();
              onClose();
            }}
            className="rounded-lg bg-accent px-6 py-2 text-sm font-medium text-white hover:bg-accent-hover"
          >
            Done
          </button>
        </div>
      </BaseModalFrame>
    );
  }

  return (
    <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={3} currentStepIndex={stepIndex} onClose={onClose}>
      {step === "connect" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">
            Authorize Contexto to access your Slack workspace. We&apos;ll redirect you to Slack for authentication.
          </p>
          <button
            onClick={handleOAuth}
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent py-2.5 text-sm font-medium text-white transition-colors hover:bg-accent-hover disabled:opacity-50"
          >
            {loading ? <Loader2 size={16} className="animate-spin" /> : <ExternalLink size={16} />}
            Connect with Slack
          </button>
        </div>
      )}
      {step === "select_channels" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">Select which channels to sync:</p>
          {channelsLoading ? (
            <div className="flex justify-center py-8">
              <Loader2 size={20} className="animate-spin text-accent" />
            </div>
          ) : (
            <div className="max-h-60 space-y-1.5 overflow-y-auto pr-1">
              {channels.map((ch) => (
                <label
                  key={ch.id}
                  className="flex cursor-pointer items-center gap-3 rounded-lg border border-input-border p-3 transition-colors hover:border-accent/50"
                >
                  <input
                    type="checkbox"
                    checked={selectedChannels.includes(ch.id)}
                    onChange={() =>
                      setSelectedChannels((p) =>
                        p.includes(ch.id) ? p.filter((c) => c !== ch.id) : [...p, ch.id]
                      )
                    }
                    className="h-4 w-4 rounded border-input-border accent-accent"
                  />
                  <div className="min-w-0 flex-1">
                    <span className="text-sm font-medium">#{ch.name}</span>
                    <span className="ml-2 text-xs text-sidebar-text-muted">
                      {ch.num_members} members
                      {ch.is_private ? " · Private" : ""}
                    </span>
                  </div>
                </label>
              ))}
              {channels.length === 0 && (
                <p className="py-4 text-center text-sm text-sidebar-text-muted">No channels found.</p>
              )}
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button onClick={onClose} className="rounded-lg border border-input-border px-4 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover">
              Cancel
            </button>
            <button
              onClick={handleSave}
              disabled={loading || selectedChannels.length === 0}
              className="flex items-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {loading && <Loader2 size={14} className="animate-spin" />}
              Save &amp; Start Sync
            </button>
          </div>
        </div>
      )}
    </BaseModalFrame>
  );
}

function ConfluenceSetupModal({
  connectorId,
  tenantId,
  projectId,
  instance,
  labels,
  onClose,
  onComplete,
}: SetupModalProps & { labels: { title: string; desc: string } }) {
  type Step = "connect" | "base_url" | "select_spaces" | "done";
  const [step, setStep] = useState<Step>(
    instance ? (instance.config?.base_url ? "select_spaces" : "base_url") : "connect"
  );
  const [baseUrl, setBaseUrl] = useState((instance?.config?.base_url as string) || "");
  const [spaces, setSpaces] = useState<ConfluenceSpace[]>([]);
  const [selectedSpaces, setSelectedSpaces] = useState<string[]>(
    (instance?.config?.spaces as string[]) || []
  );
  const [loading, setLoading] = useState(false);
  const [spacesLoading, setSpacesLoading] = useState(false);

  useEffect(() => {
    if (instance && step === "select_spaces" && baseUrl) loadSpaces();
  }, [instance, step, baseUrl]);

  async function loadSpaces() {
    if (!instance) return;
    setSpacesLoading(true);
    try {
      await updateConnectorInstance(instance.id, { base_url: baseUrl });
      const data = await fetchConfluenceSpaces(instance.id);
      setSpaces(data);
    } catch {
      setSpaces([]);
    } finally {
      setSpacesLoading(false);
    }
  }

  async function handleOAuth() {
    setLoading(true);
    try {
      const { authorize_url } = await getConnectorOAuthUrl(connectorId, tenantId, projectId);
      window.location.href = authorize_url;
    } catch {
      setLoading(false);
    }
  }

  async function handleSave() {
    if (!instance) return;
    setLoading(true);
    try {
      await updateConnectorInstance(instance.id, { spaces: selectedSpaces, base_url: baseUrl });
      await triggerConnectorSync(instance.id);
      setStep("done");
    } catch {
      // stay on page
    } finally {
      setLoading(false);
    }
  }

  const steps: Step[] = ["connect", "base_url", "select_spaces", "done"];
  const stepIndex = steps.indexOf(step);

  if (step === "done") {
    return (
      <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={4} currentStepIndex={3} onClose={onClose}>
        <div className="space-y-4 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-green-600/20">
            <Check size={24} className="text-green-400" />
          </div>
          <h3 className="text-base font-semibold">Connected!</h3>
          <p className="text-sm text-sidebar-text-muted">
            Syncing {selectedSpaces.length} {selectedSpaces.length === 1 ? "space" : "spaces"}.
            You can track progress in the Connected tab.
          </p>
          <button
            onClick={() => {
              onComplete();
              onClose();
            }}
            className="rounded-lg bg-accent px-6 py-2 text-sm font-medium text-white hover:bg-accent-hover"
          >
            Done
          </button>
        </div>
      </BaseModalFrame>
    );
  }

  return (
    <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={4} currentStepIndex={stepIndex} onClose={onClose}>
      {step === "connect" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">
            Authorize Contexto to access your Confluence. We&apos;ll redirect you to Atlassian for authentication.
          </p>
          <button
            onClick={handleOAuth}
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent py-2.5 text-sm font-medium text-white transition-colors hover:bg-accent-hover disabled:opacity-50"
          >
            {loading ? <Loader2 size={16} className="animate-spin" /> : <ExternalLink size={16} />}
            Connect with Confluence
          </button>
        </div>
      )}
      {step === "base_url" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">
            Enter your Confluence site URL (e.g. https://your-domain.atlassian.net/wiki):
          </p>
          <input
            type="url"
            value={baseUrl}
            onChange={(e) => setBaseUrl(e.target.value)}
            placeholder="https://your-domain.atlassian.net/wiki"
            className="w-full rounded-lg border border-input-border bg-input-bg px-3 py-2 text-sm text-main-text placeholder:text-sidebar-text-muted"
          />
          <div className="flex justify-end gap-2">
            <button onClick={onClose} className="rounded-lg border border-input-border px-4 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover">
              Cancel
            </button>
            <button
              onClick={() => setStep("select_spaces")}
              disabled={!baseUrl.trim()}
              className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              Next
            </button>
          </div>
        </div>
      )}
      {step === "select_spaces" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">Select which spaces to sync:</p>
          {spacesLoading ? (
            <div className="flex justify-center py-8">
              <Loader2 size={20} className="animate-spin text-accent" />
            </div>
          ) : (
            <div className="max-h-60 space-y-1.5 overflow-y-auto pr-1">
              {spaces.map((s) => (
                <label
                  key={s.key}
                  className="flex cursor-pointer items-center gap-3 rounded-lg border border-input-border p-3 transition-colors hover:border-accent/50"
                >
                  <input
                    type="checkbox"
                    checked={selectedSpaces.includes(s.key)}
                    onChange={() =>
                      setSelectedSpaces((p) =>
                        p.includes(s.key) ? p.filter((k) => k !== s.key) : [...p, s.key]
                      )
                    }
                    className="h-4 w-4 rounded border-input-border accent-accent"
                  />
                  <span className="text-sm font-medium">{s.name}</span>
                  <span className="text-xs text-sidebar-text-muted">({s.key})</span>
                </label>
              ))}
              {spaces.length === 0 && (
                <p className="py-4 text-center text-sm text-sidebar-text-muted">No spaces found.</p>
              )}
            </div>
          )}
          <div className="flex justify-between">
            <button
              onClick={() => setStep("base_url")}
              className="rounded-lg border border-input-border px-4 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover"
            >
              Back
            </button>
            <button
              onClick={handleSave}
              disabled={loading || selectedSpaces.length === 0}
              className="flex items-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {loading && <Loader2 size={14} className="animate-spin" />}
              Save &amp; Start Sync
            </button>
          </div>
        </div>
      )}
    </BaseModalFrame>
  );
}

function JiraSetupModal({
  connectorId,
  tenantId,
  projectId,
  instance,
  labels,
  onClose,
  onComplete,
}: SetupModalProps & { labels: { title: string; desc: string } }) {
  type Step = "connect" | "base_url" | "select_projects" | "done";
  const [step, setStep] = useState<Step>(
    instance ? (instance.config?.base_url ? "select_projects" : "base_url") : "connect"
  );
  const [baseUrl, setBaseUrl] = useState((instance?.config?.base_url as string) || "");
  const [projects, setProjects] = useState<JiraProject[]>([]);
  const [selectedProjects, setSelectedProjects] = useState<string[]>(
    (instance?.config?.projects as string[]) || []
  );
  const [loading, setLoading] = useState(false);
  const [projectsLoading, setProjectsLoading] = useState(false);

  useEffect(() => {
    if (instance && step === "select_projects" && baseUrl) loadProjects();
  }, [instance, step, baseUrl]);

  async function loadProjects() {
    if (!instance) return;
    setProjectsLoading(true);
    try {
      await updateConnectorInstance(instance.id, { base_url: baseUrl });
      const data = await fetchJiraProjects(instance.id);
      setProjects(data);
    } catch {
      setProjects([]);
    } finally {
      setProjectsLoading(false);
    }
  }

  async function handleOAuth() {
    setLoading(true);
    try {
      const { authorize_url } = await getConnectorOAuthUrl(connectorId, tenantId, projectId);
      window.location.href = authorize_url;
    } catch {
      setLoading(false);
    }
  }

  async function handleSave() {
    if (!instance) return;
    setLoading(true);
    try {
      await updateConnectorInstance(instance.id, { projects: selectedProjects, base_url: baseUrl });
      await triggerConnectorSync(instance.id);
      setStep("done");
    } catch {
      // stay on page
    } finally {
      setLoading(false);
    }
  }

  const steps: Step[] = ["connect", "base_url", "select_projects", "done"];
  const stepIndex = steps.indexOf(step);

  if (step === "done") {
    return (
      <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={4} currentStepIndex={3} onClose={onClose}>
        <div className="space-y-4 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-green-600/20">
            <Check size={24} className="text-green-400" />
          </div>
          <h3 className="text-base font-semibold">Connected!</h3>
          <p className="text-sm text-sidebar-text-muted">
            Syncing {selectedProjects.length} {selectedProjects.length === 1 ? "project" : "projects"}.
            You can track progress in the Connected tab.
          </p>
          <button
            onClick={() => {
              onComplete();
              onClose();
            }}
            className="rounded-lg bg-accent px-6 py-2 text-sm font-medium text-white hover:bg-accent-hover"
          >
            Done
          </button>
        </div>
      </BaseModalFrame>
    );
  }

  return (
    <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={4} currentStepIndex={stepIndex} onClose={onClose}>
      {step === "connect" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">
            Authorize Contexto to access your Jira. We&apos;ll redirect you to Atlassian for authentication.
          </p>
          <button
            onClick={handleOAuth}
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent py-2.5 text-sm font-medium text-white transition-colors hover:bg-accent-hover disabled:opacity-50"
          >
            {loading ? <Loader2 size={16} className="animate-spin" /> : <ExternalLink size={16} />}
            Connect with Jira
          </button>
        </div>
      )}
      {step === "base_url" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">
            Enter your Jira site URL (e.g. https://your-domain.atlassian.net):
          </p>
          <input
            type="url"
            value={baseUrl}
            onChange={(e) => setBaseUrl(e.target.value)}
            placeholder="https://your-domain.atlassian.net"
            className="w-full rounded-lg border border-input-border bg-input-bg px-3 py-2 text-sm text-main-text placeholder:text-sidebar-text-muted"
          />
          <div className="flex justify-end gap-2">
            <button onClick={onClose} className="rounded-lg border border-input-border px-4 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover">
              Cancel
            </button>
            <button
              onClick={() => setStep("select_projects")}
              disabled={!baseUrl.trim()}
              className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              Next
            </button>
          </div>
        </div>
      )}
      {step === "select_projects" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">Select which projects to sync:</p>
          {projectsLoading ? (
            <div className="flex justify-center py-8">
              <Loader2 size={20} className="animate-spin text-accent" />
            </div>
          ) : (
            <div className="max-h-60 space-y-1.5 overflow-y-auto pr-1">
              {projects.map((p) => (
                <label
                  key={p.key}
                  className="flex cursor-pointer items-center gap-3 rounded-lg border border-input-border p-3 transition-colors hover:border-accent/50"
                >
                  <input
                    type="checkbox"
                    checked={selectedProjects.includes(p.key)}
                    onChange={() =>
                      setSelectedProjects((prev) =>
                        prev.includes(p.key) ? prev.filter((k) => k !== p.key) : [...prev, p.key]
                      )
                    }
                    className="h-4 w-4 rounded border-input-border accent-accent"
                  />
                  <span className="text-sm font-medium">{p.name}</span>
                  <span className="text-xs text-sidebar-text-muted">({p.key})</span>
                </label>
              ))}
              {projects.length === 0 && (
                <p className="py-4 text-center text-sm text-sidebar-text-muted">No projects found.</p>
              )}
            </div>
          )}
          <div className="flex justify-between">
            <button
              onClick={() => setStep("base_url")}
              className="rounded-lg border border-input-border px-4 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover"
            >
              Back
            </button>
            <button
              onClick={handleSave}
              disabled={loading || selectedProjects.length === 0}
              className="flex items-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {loading && <Loader2 size={14} className="animate-spin" />}
              Save &amp; Start Sync
            </button>
          </div>
        </div>
      )}
    </BaseModalFrame>
  );
}

function splitList(value: string): string[] {
  return value
    .split(/\r?\n|,/)
    .map((v) => v.trim())
    .filter(Boolean);
}

function AzureDevOpsSetupModal({
  connectorId,
  tenantId,
  projectId,
  instance,
  labels,
  onClose,
  onComplete,
}: SetupModalProps & { labels: { title: string; desc: string } }) {
  const [displayName, setDisplayName] = useState(instance?.display_name || "Azure DevOps");
  const [token, setToken] = useState("");
  const [organization, setOrganization] = useState((instance?.config?.organization as string) || "");
  const [projectsText, setProjectsText] = useState(
    ((instance?.config?.projects as string[]) || []).join("\n")
  );
  const [reposText, setReposText] = useState(
    ((instance?.config?.repos as string[]) || []).join("\n")
  );
  const [sourceTypes, setSourceTypes] = useState<string[]>(
    ((instance?.config?.source_types as string[]) || ["work_items", "wiki", "repos"])
  );
  const [loading, setLoading] = useState(false);
  const [done, setDone] = useState(false);

  const sourceOptions = [
    { id: "work_items", label: "Work Items" },
    { id: "wiki", label: "Wiki Pages" },
    { id: "repos", label: "Repositories" },
  ];

  async function handleSave() {
    setLoading(true);
    try {
      const config = {
        organization: organization.trim(),
        projects: splitList(projectsText),
        repos: splitList(reposText),
        source_types: sourceTypes,
      };
      let instanceId = instance?.id;
      if (instanceId) {
        await updateConnectorInstance(instanceId, {
          organization: config.organization,
          projects: config.projects,
          repos: config.repos,
          source_types: config.source_types,
        });
      } else {
        const created = await createConnectorInstance({
          connector_id: connectorId,
          tenant_id: tenantId,
          project_id: projectId,
          display_name: displayName.trim() || "Azure DevOps",
          token: token.trim(),
          config,
        });
        instanceId = created.id;
      }
      if (instanceId) {
        await triggerConnectorSync(instanceId);
      }
      setDone(true);
    } finally {
      setLoading(false);
    }
  }

  if (done) {
    return (
      <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={1} currentStepIndex={0} onClose={onClose}>
        <div className="space-y-4 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-green-600/20">
            <Check size={24} className="text-green-400" />
          </div>
          <h3 className="text-base font-semibold">Connected!</h3>
          <p className="text-sm text-sidebar-text-muted">Azure DevOps sync has started.</p>
          <button
            onClick={() => {
              onComplete();
              onClose();
            }}
            className="rounded-lg bg-accent px-6 py-2 text-sm font-medium text-white hover:bg-accent-hover"
          >
            Done
          </button>
        </div>
      </BaseModalFrame>
    );
  }

  return (
    <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={1} currentStepIndex={0} onClose={onClose}>
      <div className="space-y-4">
        {!instance && (
          <>
            <div className="space-y-1">
              <label className="text-xs font-medium text-sidebar-text-muted">Connection Name</label>
              <input
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                className="w-full rounded-lg border border-input-border bg-input-bg px-3 py-2 text-sm"
                placeholder="Azure DevOps"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-sidebar-text-muted">Personal Access Token</label>
              <input
                type="password"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                className="w-full rounded-lg border border-input-border bg-input-bg px-3 py-2 text-sm"
                placeholder="Enter Azure DevOps PAT"
              />
            </div>
          </>
        )}
        <div className="space-y-1">
          <label className="text-xs font-medium text-sidebar-text-muted">Organization</label>
          <input
            value={organization}
            onChange={(e) => setOrganization(e.target.value)}
            className="w-full rounded-lg border border-input-border bg-input-bg px-3 py-2 text-sm"
            placeholder="my-org or https://dev.azure.com/my-org"
          />
        </div>
        <div className="space-y-1">
          <label className="text-xs font-medium text-sidebar-text-muted">Projects (comma or newline separated)</label>
          <textarea
            value={projectsText}
            onChange={(e) => setProjectsText(e.target.value)}
            className="h-20 w-full rounded-lg border border-input-border bg-input-bg px-3 py-2 text-sm"
            placeholder={"ProjectA\nProjectB"}
          />
        </div>
        <div className="space-y-1">
          <label className="text-xs font-medium text-sidebar-text-muted">Repos (optional, project/repo per line)</label>
          <textarea
            value={reposText}
            onChange={(e) => setReposText(e.target.value)}
            className="h-20 w-full rounded-lg border border-input-border bg-input-bg px-3 py-2 text-sm"
            placeholder={"ProjectA/repo-1\nProjectB/repo-2"}
          />
        </div>
        <div className="space-y-2">
          <p className="text-xs font-medium text-sidebar-text-muted">Source Types</p>
          {sourceOptions.map((opt) => (
            <label
              key={opt.id}
              className="flex cursor-pointer items-center gap-3 rounded-lg border border-input-border p-2.5"
            >
              <input
                type="checkbox"
                checked={sourceTypes.includes(opt.id)}
                onChange={() =>
                  setSourceTypes((current) =>
                    current.includes(opt.id)
                      ? current.filter((value) => value !== opt.id)
                      : [...current, opt.id]
                  )
                }
                className="h-4 w-4 rounded border-input-border accent-accent"
              />
              <span className="text-sm">{opt.label}</span>
            </label>
          ))}
        </div>
        <div className="flex justify-end gap-2">
          <button
            onClick={onClose}
            className="rounded-lg border border-input-border px-4 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover"
          >
            Cancel
          </button>
          <button
            onClick={handleSave}
            disabled={
              loading ||
              !organization.trim() ||
              splitList(projectsText).length === 0 ||
              sourceTypes.length === 0 ||
              (!instance && !token.trim())
            }
            className="flex items-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
          >
            {loading && <Loader2 size={14} className="animate-spin" />}
            Save &amp; Start Sync
          </button>
        </div>
      </div>
    </BaseModalFrame>
  );
}

function SharePointSetupModal({
  connectorId,
  tenantId,
  projectId,
  instance,
  labels,
  onClose,
  onComplete,
}: SetupModalProps & { labels: { title: string; desc: string } }) {
  const [displayName, setDisplayName] = useState(instance?.display_name || "SharePoint");
  const [sitesText, setSitesText] = useState(
    ((instance?.config?.sites as string[]) || []).join("\n")
  );
  const [librariesText, setLibrariesText] = useState(
    ((instance?.config?.libraries as string[]) || []).join("\n")
  );
  const [loading, setLoading] = useState(false);
  const [done, setDone] = useState(false);

  async function handleSave() {
    setLoading(true);
    try {
      const config = {
        sites: splitList(sitesText),
        libraries: splitList(librariesText),
      };
      let instanceId = instance?.id;
      if (instanceId) {
        await updateConnectorInstance(instanceId, {
          sites: config.sites,
          libraries: config.libraries,
        });
      } else {
        const created = await createConnectorInstance({
          connector_id: connectorId,
          tenant_id: tenantId,
          project_id: projectId,
          display_name: displayName.trim() || "SharePoint",
          credentials: { auth_mode: "app_credentials" },
          config,
        });
        instanceId = created.id;
      }
      if (instanceId) {
        await triggerConnectorSync(instanceId);
      }
      setDone(true);
    } finally {
      setLoading(false);
    }
  }

  if (done) {
    return (
      <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={1} currentStepIndex={0} onClose={onClose}>
        <div className="space-y-4 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-green-600/20">
            <Check size={24} className="text-green-400" />
          </div>
          <h3 className="text-base font-semibold">Connected!</h3>
          <p className="text-sm text-sidebar-text-muted">SharePoint sync has started.</p>
          <button
            onClick={() => {
              onComplete();
              onClose();
            }}
            className="rounded-lg bg-accent px-6 py-2 text-sm font-medium text-white hover:bg-accent-hover"
          >
            Done
          </button>
        </div>
      </BaseModalFrame>
    );
  }

  return (
    <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={1} currentStepIndex={0} onClose={onClose}>
      <div className="space-y-4">
        {!instance && (
          <div className="space-y-1">
            <label className="text-xs font-medium text-sidebar-text-muted">Connection Name</label>
            <input
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              className="w-full rounded-lg border border-input-border bg-input-bg px-3 py-2 text-sm"
              placeholder="SharePoint"
            />
          </div>
        )}
        <div className="space-y-1">
          <label className="text-xs font-medium text-sidebar-text-muted">Site IDs or URLs (one per line)</label>
          <textarea
            value={sitesText}
            onChange={(e) => setSitesText(e.target.value)}
            className="h-24 w-full rounded-lg border border-input-border bg-input-bg px-3 py-2 text-sm"
            placeholder={"https://contoso.sharepoint.com/sites/engineering\nhttps://contoso.sharepoint.com/sites/support"}
          />
        </div>
        <div className="space-y-1">
          <label className="text-xs font-medium text-sidebar-text-muted">Libraries (optional)</label>
          <textarea
            value={librariesText}
            onChange={(e) => setLibrariesText(e.target.value)}
            className="h-16 w-full rounded-lg border border-input-border bg-input-bg px-3 py-2 text-sm"
            placeholder={"Documents\nPolicies"}
          />
          <p className="text-xs text-sidebar-text-muted">
            Uses app credentials from backend env (`SHAREPOINT_TENANT_ID`, `SHAREPOINT_CLIENT_ID`, `SHAREPOINT_CLIENT_SECRET`).
          </p>
        </div>
        <div className="flex justify-end gap-2">
          <button
            onClick={onClose}
            className="rounded-lg border border-input-border px-4 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover"
          >
            Cancel
          </button>
          <button
            onClick={handleSave}
            disabled={loading || splitList(sitesText).length === 0}
            className="flex items-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
          >
            {loading && <Loader2 size={14} className="animate-spin" />}
            Save &amp; Start Sync
          </button>
        </div>
      </div>
    </BaseModalFrame>
  );
}

function TeamsSetupModal({
  connectorId,
  tenantId,
  projectId,
  instance,
  labels,
  onClose,
  onComplete,
}: SetupModalProps & { labels: { title: string; desc: string } }) {
  type Step = "connect" | "select_channels" | "done";
  const [step, setStep] = useState<Step>(instance ? "select_channels" : "connect");
  const [channels, setChannels] = useState<TeamsChannel[]>([]);
  const [selectedKeys, setSelectedKeys] = useState<string[]>(() => {
    const existing = (instance?.config?.teams_channels as TeamsChannel[] | undefined) || [];
    return existing.map(teamsChannelKey);
  });
  const [loading, setLoading] = useState(false);
  const [channelsLoading, setChannelsLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    if (instance && step === "select_channels") loadChannels();
  }, [instance, step]);

  async function loadChannels() {
    if (!instance) return;
    setChannelsLoading(true);
    setLoadError(null);
    try {
      const data = await fetchTeamsChannels(instance.id);
      setChannels(data);
    } catch {
      setChannels([]);
      setLoadError("Failed to load Teams channels. Reconnect or try again.");
    } finally {
      setChannelsLoading(false);
    }
  }

  async function handleOAuth() {
    setLoading(true);
    try {
      const { authorize_url } = await getConnectorOAuthUrl(connectorId, tenantId, projectId);
      window.location.href = authorize_url;
    } catch {
      setLoading(false);
    }
  }

  async function handleSave() {
    if (!instance) return;
    setLoading(true);
    try {
      const selected = channels.filter((ch) => selectedKeys.includes(teamsChannelKey(ch)));
      await updateConnectorInstance(instance.id, {
        teams_channels: toTeamsChannelsConfig(selected),
      });
      await triggerConnectorSync(instance.id);
      setStep("done");
    } catch {
      // stay on page
    } finally {
      setLoading(false);
    }
  }

  const steps: Step[] = ["connect", "select_channels", "done"];
  const stepIndex = steps.indexOf(step);

  if (step === "done") {
    return (
      <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={3} currentStepIndex={2} onClose={onClose}>
        <div className="space-y-4 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-green-600/20">
            <Check size={24} className="text-green-400" />
          </div>
          <h3 className="text-base font-semibold">Connected!</h3>
          <p className="text-sm text-sidebar-text-muted">
            Syncing {selectedKeys.length} {selectedKeys.length === 1 ? "channel" : "channels"}.
            You can track progress in the Connected tab.
          </p>
          <button
            onClick={() => {
              onComplete();
              onClose();
            }}
            className="rounded-lg bg-accent px-6 py-2 text-sm font-medium text-white hover:bg-accent-hover"
          >
            Done
          </button>
        </div>
      </BaseModalFrame>
    );
  }

  return (
    <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={3} currentStepIndex={stepIndex} onClose={onClose}>
      {step === "connect" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">
            Authorize Contexto to read your joined Teams and standard channels. We&apos;ll redirect you to Microsoft for authentication.
          </p>
          <button
            onClick={handleOAuth}
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent py-2.5 text-sm font-medium text-white transition-colors hover:bg-accent-hover disabled:opacity-50"
          >
            {loading ? <Loader2 size={16} className="animate-spin" /> : <ExternalLink size={16} />}
            Connect with Microsoft Teams
          </button>
        </div>
      )}
      {step === "select_channels" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">Select which Teams channels to sync:</p>
          {channelsLoading ? (
            <div className="flex justify-center py-8">
              <Loader2 size={20} className="animate-spin text-accent" />
            </div>
          ) : (
            <div className="max-h-60 space-y-1.5 overflow-y-auto pr-1">
              {channels.map((ch) => {
                const key = teamsChannelKey(ch);
                return (
                  <label
                    key={key}
                    className="flex cursor-pointer items-center gap-3 rounded-lg border border-input-border p-3 transition-colors hover:border-accent/50"
                  >
                    <input
                      type="checkbox"
                      checked={selectedKeys.includes(key)}
                      onChange={() =>
                        setSelectedKeys((prev) =>
                          prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]
                        )
                      }
                      className="h-4 w-4 rounded border-input-border accent-accent"
                    />
                    <div className="min-w-0 flex-1">
                      <span className="text-sm font-medium">
                        {ch.team_name} / {ch.channel_name}
                      </span>
                    </div>
                  </label>
                );
              })}
              {channels.length === 0 && (
                <p className="py-4 text-center text-sm text-sidebar-text-muted">
                  {loadError || "No standard Teams channels found."}
                </p>
              )}
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button
              onClick={onClose}
              className="rounded-lg border border-input-border px-4 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover"
            >
              Cancel
            </button>
            <button
              onClick={handleSave}
              disabled={
                loading ||
                channelsLoading ||
                channels.filter((ch) => selectedKeys.includes(teamsChannelKey(ch))).length === 0
              }
              className="flex items-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {loading && <Loader2 size={14} className="animate-spin" />}
              Save &amp; Start Sync
            </button>
          </div>
        </div>
      )}
    </BaseModalFrame>
  );
}

function OneNoteSetupModal({
  connectorId,
  tenantId,
  projectId,
  instance,
  labels,
  onClose,
  onComplete,
}: SetupModalProps & { labels: { title: string; desc: string } }) {
  type Step = "connect" | "select_sections" | "done";
  const [step, setStep] = useState<Step>(instance ? "select_sections" : "connect");
  const [sections, setSections] = useState<OneNoteSection[]>([]);
  const [selectedKeys, setSelectedKeys] = useState<string[]>(() => {
    const existing = (instance?.config?.onenote_sections as OneNoteSection[] | undefined) || [];
    return existing.map(oneNoteSectionKey);
  });
  const [loading, setLoading] = useState(false);
  const [sectionsLoading, setSectionsLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    if (instance && step === "select_sections") loadSections();
  }, [instance, step]);

  async function loadSections() {
    if (!instance) return;
    setSectionsLoading(true);
    setLoadError(null);
    try {
      const data = await fetchOneNoteSections(instance.id);
      setSections(data);
    } catch {
      setSections([]);
      setLoadError("Failed to load OneNote sections. Reconnect or try again.");
    } finally {
      setSectionsLoading(false);
    }
  }

  async function handleOAuth() {
    setLoading(true);
    try {
      const { authorize_url } = await getConnectorOAuthUrl(connectorId, tenantId, projectId);
      window.location.href = authorize_url;
    } catch {
      setLoading(false);
    }
  }

  async function handleSave() {
    if (!instance) return;
    setLoading(true);
    try {
      const selected = sections.filter((section) => selectedKeys.includes(oneNoteSectionKey(section)));
      await updateConnectorInstance(instance.id, {
        onenote_sections: toOneNoteSectionsConfig(selected),
      });
      await triggerConnectorSync(instance.id);
      setStep("done");
    } catch {
      // stay on page
    } finally {
      setLoading(false);
    }
  }

  const steps: Step[] = ["connect", "select_sections", "done"];
  const stepIndex = steps.indexOf(step);

  if (step === "done") {
    return (
      <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={3} currentStepIndex={2} onClose={onClose}>
        <div className="space-y-4 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-green-600/20">
            <Check size={24} className="text-green-400" />
          </div>
          <h3 className="text-base font-semibold">Connected!</h3>
          <p className="text-sm text-sidebar-text-muted">
            Syncing {selectedKeys.length} {selectedKeys.length === 1 ? "section" : "sections"}.
            You can track progress in the Connected tab.
          </p>
          <button
            onClick={() => {
              onComplete();
              onClose();
            }}
            className="rounded-lg bg-accent px-6 py-2 text-sm font-medium text-white hover:bg-accent-hover"
          >
            Done
          </button>
        </div>
      </BaseModalFrame>
    );
  }

  return (
    <BaseModalFrame connectorId={connectorId} labels={labels} stepCount={3} currentStepIndex={stepIndex} onClose={onClose}>
      {step === "connect" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">
            Authorize Contexto to read your OneNote notebooks. We&apos;ll redirect you to Microsoft for authentication.
          </p>
          <button
            onClick={handleOAuth}
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent py-2.5 text-sm font-medium text-white transition-colors hover:bg-accent-hover disabled:opacity-50"
          >
            {loading ? <Loader2 size={16} className="animate-spin" /> : <ExternalLink size={16} />}
            Connect with OneNote
          </button>
        </div>
      )}
      {step === "select_sections" && (
        <div className="space-y-4">
          <p className="text-sm text-sidebar-text-muted">Select which OneNote sections to sync:</p>
          {sectionsLoading ? (
            <div className="flex justify-center py-8">
              <Loader2 size={20} className="animate-spin text-accent" />
            </div>
          ) : (
            <div className="max-h-60 space-y-1.5 overflow-y-auto pr-1">
              {sections.map((section) => {
                const key = oneNoteSectionKey(section);
                return (
                  <label
                    key={key}
                    className="flex cursor-pointer items-center gap-3 rounded-lg border border-input-border p-3 transition-colors hover:border-accent/50"
                  >
                    <input
                      type="checkbox"
                      checked={selectedKeys.includes(key)}
                      onChange={() =>
                        setSelectedKeys((prev) =>
                          prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]
                        )
                      }
                      className="h-4 w-4 rounded border-input-border accent-accent"
                    />
                    <div className="min-w-0 flex-1">
                      <span className="text-sm font-medium">
                        {section.notebook_name} / {section.section_name}
                      </span>
                    </div>
                  </label>
                );
              })}
              {sections.length === 0 && (
                <p className="py-4 text-center text-sm text-sidebar-text-muted">
                  {loadError || "No OneNote sections found."}
                </p>
              )}
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button
              onClick={onClose}
              className="rounded-lg border border-input-border px-4 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover"
            >
              Cancel
            </button>
            <button
              onClick={handleSave}
              disabled={
                loading ||
                sectionsLoading ||
                sections.filter((section) => selectedKeys.includes(oneNoteSectionKey(section)))
                  .length === 0
              }
              className="flex items-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {loading && <Loader2 size={14} className="animate-spin" />}
              Save &amp; Start Sync
            </button>
          </div>
        </div>
      )}
    </BaseModalFrame>
  );
}
