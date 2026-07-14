import type { AgentMode } from "@/types";

interface ModeResultPanelProps {
  mode?: AgentMode | string | null;
  summary?: Record<string, unknown> | null;
}

function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === "string");
}

export function ModeResultPanel({ mode, summary }: ModeResultPanelProps) {
  if (!mode || !summary) return null;

  const modeLabel = mode.replaceAll("_", " ");

  if (mode === "root_cause") {
    const causes = Array.isArray(summary.root_causes) ? summary.root_causes : [];
    if (causes.length === 0) return null;
    return (
      <div className="rounded-lg border border-sidebar-border/60 bg-sidebar-hover/20 p-3">
        <p className="mb-2 text-xs font-semibold uppercase text-sidebar-text-muted">{modeLabel}</p>
        <div className="space-y-2 text-sm text-sidebar-text">
          {causes.slice(0, 3).map((cause, index) => {
            const hypothesis =
              typeof cause === "object" && cause && "hypothesis" in cause
                ? String(cause.hypothesis)
                : "Potential hypothesis";
            return (
              <p key={`${hypothesis}-${index}`} className="text-xs">
                {index + 1}. {hypothesis}
              </p>
            );
          })}
        </div>
      </div>
    );
  }

  if (mode === "fix_plan") {
    const steps = asStringArray(summary.fix_steps);
    if (steps.length === 0) return null;
    return (
      <div className="rounded-lg border border-sidebar-border/60 bg-sidebar-hover/20 p-3">
        <p className="mb-2 text-xs font-semibold uppercase text-sidebar-text-muted">{modeLabel}</p>
        <div className="space-y-1 text-xs text-sidebar-text">
          {steps.map((step, index) => (
            <p key={`${step}-${index}`}>{index + 1}. {step}</p>
          ))}
        </div>
      </div>
    );
  }

  if (mode === "knowledge_gap") {
    const topics = asStringArray(summary.missing_topics);
    if (topics.length === 0) return null;
    return (
      <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3">
        <p className="mb-2 text-xs font-semibold uppercase text-amber-300">Missing knowledge</p>
        <div className="space-y-1 text-xs text-amber-100">
          {topics.map((topic, index) => (
            <p key={`${topic}-${index}`}>- {topic}</p>
          ))}
        </div>
      </div>
    );
  }

  if (mode === "policy_compliance") {
    const verdict = typeof summary.policy_verdict === "string" ? summary.policy_verdict : "unknown";
    const needsException = Boolean(summary.exception_required);
    return (
      <div className="rounded-lg border border-blue-500/40 bg-blue-500/10 p-3 text-xs text-blue-100">
        <p className="font-semibold uppercase text-blue-300">Policy verdict</p>
        <p className="mt-1">{verdict}</p>
        {needsException && <p className="mt-1 text-blue-200">Exception approval required.</p>}
      </div>
    );
  }

  if (mode === "incident_commander") {
    const plan = asStringArray(summary.next_30_min_plan);
    if (plan.length === 0) return null;
    return (
      <div className="rounded-lg border border-red-500/40 bg-red-500/10 p-3">
        <p className="mb-2 text-xs font-semibold uppercase text-red-300">Next 30 min plan</p>
        <div className="space-y-1 text-xs text-red-100">
          {plan.map((item, index) => (
            <p key={`${item}-${index}`}>- {item}</p>
          ))}
        </div>
      </div>
    );
  }

  if (mode === "onboarding_tutor") {
    const lessons = asStringArray(summary.lesson_plan);
    if (lessons.length === 0) return null;
    return (
      <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-3">
        <p className="mb-2 text-xs font-semibold uppercase text-emerald-300">Tutor lesson plan</p>
        <div className="space-y-1 text-xs text-emerald-100">
          {lessons.map((lesson, index) => (
            <p key={`${lesson}-${index}`}>{index + 1}. {lesson}</p>
          ))}
        </div>
      </div>
    );
  }

  return null;
}
