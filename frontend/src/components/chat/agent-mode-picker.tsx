"use client";

import { Sparkles } from "lucide-react";

import { useAgentModeContext } from "@/hooks/use-agent-mode-context";
import type { AgentMode } from "@/types";

const MODE_OPTIONS: Array<{ value: AgentMode; label: string }> = [
  { value: "pipeline", label: "Pipeline" },
  { value: "research", label: "Research" },
  { value: "triage", label: "Triage" },
  { value: "root_cause", label: "Root-Cause" },
  { value: "fix_plan", label: "Fix-Plan" },
  { value: "knowledge_gap", label: "Knowledge-Gap" },
  { value: "policy_compliance", label: "Policy" },
  { value: "incident_commander", label: "Incident" },
  { value: "onboarding_tutor", label: "Tutor" },
];

export function AgentModePicker() {
  const { selectedAgentMode, setSelectedAgentMode } = useAgentModeContext();

  return (
    <label className="flex items-center gap-2 rounded-lg bg-sidebar-hover/50 border border-sidebar-border/50 px-2.5 py-1.5 text-xs text-sidebar-text">
      <Sparkles size={14} className="text-sidebar-text-muted" />
      <span className="text-sidebar-text-muted">Mode</span>
      <select
        value={selectedAgentMode}
        onChange={(event) => setSelectedAgentMode(event.target.value as AgentMode)}
        className="bg-transparent text-sidebar-text outline-none"
      >
        {MODE_OPTIONS.map((option) => (
          <option key={option.value} value={option.value} className="bg-sidebar-bg text-sidebar-text">
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}
