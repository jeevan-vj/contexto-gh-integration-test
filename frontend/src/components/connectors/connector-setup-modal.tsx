"use client";

import { useState, useEffect } from "react";
import { X, ExternalLink, Loader2, Check } from "lucide-react";
import type { ConnectorInstance, GitHubRepo } from "@/types";
import {
  getGitHubOAuthUrl,
  fetchGitHubRepos,
  updateConnectorInstance,
  triggerConnectorSync,
} from "@/lib/api-client";
import { ConnectorIcon } from "./connector-icons";

type Step = "connect" | "select_repos" | "configure" | "done";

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
    if (instance && step === "select_repos") {
      loadRepos();
    }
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
      const { authorize_url } = await getGitHubOAuthUrl(tenantId, projectId);
      window.location.href = authorize_url;
    } catch {
      setLoading(false);
    }
  }

  function toggleRepo(fullName: string) {
    setSelectedRepos((prev) =>
      prev.includes(fullName) ? prev.filter((r) => r !== fullName) : [...prev, fullName]
    );
  }

  function toggleSource(id: string) {
    setSelectedSources((prev) =>
      prev.includes(id) ? prev.filter((s) => s !== id) : [...prev, id]
    );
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
            <h2 className="text-lg font-semibold">Connect GitHub</h2>
            <p className="text-xs text-sidebar-text-muted">
              Sync repos, issues, PRs, and more into your knowledge base
            </p>
          </div>
        </div>

        {/* Step indicators */}
        <div className="mb-6 flex gap-2">
          {["connect", "select_repos", "configure", "done"].map((s, i) => (
            <div
              key={s}
              className={`h-1 flex-1 rounded-full ${
                i <= ["connect", "select_repos", "configure", "done"].indexOf(step)
                  ? "bg-accent"
                  : "bg-input-border"
              }`}
            />
          ))}
        </div>

        {/* Step: Connect */}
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
              {loading ? (
                <Loader2 size={16} className="animate-spin" />
              ) : (
                <ExternalLink size={16} />
              )}
              Connect with GitHub
            </button>
          </div>
        )}

        {/* Step: Select repos */}
        {step === "select_repos" && (
          <div className="space-y-4">
            <p className="text-sm text-sidebar-text-muted">Select which repositories to sync:</p>
            {reposLoading ? (
              <div className="flex items-center justify-center py-8">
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
                      onChange={() => toggleRepo(repo.full_name)}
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
              <button
                onClick={onClose}
                className="rounded-lg border border-input-border px-4 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover"
                title="Cancel setup"
              >
                Cancel
              </button>
              <button
                onClick={() => setStep("configure")}
                disabled={selectedRepos.length === 0}
                className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
                title="Continue to source type configuration"
              >
                Next
              </button>
            </div>
          </div>
        )}

        {/* Step: Configure source types */}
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
                    onChange={() => toggleSource(st.id)}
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

        {/* Step: Done */}
        {step === "done" && (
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
        )}
      </div>
    </div>
  );
}
