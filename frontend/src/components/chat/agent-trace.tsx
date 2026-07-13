import type { AgentStep, Verification } from "@/types";

type AgentTraceProps = {
  steps?: AgentStep[];
  verification?: Verification | null;
  className?: string;
};

function groundednessLabel(verification: Verification | null | undefined): string {
  if (!verification || !verification.enabled) {
    return "Verification off";
  }
  if (verification.verdict === "grounded") {
    return "Grounded";
  }
  if (verification.verdict === "partially_grounded") {
    return "Partially grounded";
  }
  if (verification.verdict === "needs_retry") {
    return "Retrying grounding";
  }
  return "Ungrounded";
}

function groundednessClass(verification: Verification | null | undefined): string {
  if (!verification || !verification.enabled) {
    return "bg-sidebar-hover text-sidebar-text-muted border border-sidebar-border";
  }
  if (verification.verdict === "grounded") {
    return "bg-green-600/20 text-green-400 border border-green-500/30";
  }
  if (verification.verdict === "partially_grounded" || verification.verdict === "needs_retry") {
    return "bg-yellow-600/20 text-yellow-400 border border-yellow-500/30";
  }
  return "bg-red-600/20 text-red-400 border border-red-500/30";
}

export function AgentTrace({ steps = [], verification = null, className = "" }: AgentTraceProps) {
  const hasTrace = steps.length > 0 || Boolean(verification);
  if (!hasTrace) {
    return null;
  }

  const faithfulnessPct =
    verification && verification.enabled ? `${Math.round((verification.faithfulness || 0) * 100)}%` : null;

  return (
    <div className={`rounded-xl border border-sidebar-border/60 bg-sidebar-hover/20 p-3 ${className}`.trim()}>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium ${groundednessClass(verification)}`}>
          {groundednessLabel(verification)}
        </span>
        {faithfulnessPct && (
          <span className="text-[10px] text-sidebar-text-muted">Faithfulness {faithfulnessPct}</span>
        )}
      </div>

      {steps.length > 0 && (
        <details>
          <summary className="cursor-pointer select-none text-xs font-medium text-sidebar-text">
            Agent reasoning ({steps.length} step{steps.length === 1 ? "" : "s"})
          </summary>
          <div className="mt-2 space-y-2">
            {steps.map((step, idx) => (
              <div
                key={`${step.step}-${idx}`}
                className="rounded-lg border border-sidebar-border/50 bg-main-bg/40 px-2.5 py-2"
              >
                <p className="text-[11px] font-semibold uppercase tracking-wide text-sidebar-text-muted">
                  {step.step.replaceAll("_", " ")}
                </p>
                <p className="text-xs text-sidebar-text">{step.detail}</p>
              </div>
            ))}
          </div>
        </details>
      )}

      {verification?.unsupported_claims && verification.unsupported_claims.length > 0 && (
        <div className="mt-2">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-sidebar-text-muted">Unsupported claims</p>
          <p className="text-xs text-sidebar-text">{verification.unsupported_claims.join(" • ")}</p>
        </div>
      )}
    </div>
  );
}
