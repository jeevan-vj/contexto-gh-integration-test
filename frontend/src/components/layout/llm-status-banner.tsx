"use client";

import { useEffect, useState } from "react";
import { AlertCircle, Info } from "lucide-react";

import { fetchLlmStatus, fetchTenantIndexMetadata } from "@/lib/api-client";
import { useTenantContext } from "@/hooks/use-tenant-context";
import {
  formatIndexBannerMessage,
  getLlmHealthAlerts,
  type BannerMessage,
} from "@/lib/llm-health";

const variantStyles: Record<BannerMessage["variant"], string> = {
  error: "border-red-500/40 bg-red-950/40 text-red-100",
  warning: "border-amber-500/40 bg-amber-950/40 text-amber-100",
  info: "border-sky-500/30 bg-sky-950/30 text-sky-100",
};

function BannerRow({ message }: { message: BannerMessage }) {
  const Icon = message.variant === "info" ? Info : AlertCircle;
  return (
    <div
      className={`flex items-start gap-2 border-b px-4 py-2 text-sm ${variantStyles[message.variant]}`}
      role={message.variant === "error" ? "alert" : "status"}
    >
      <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <p>{message.text}</p>
    </div>
  );
}

export function LlmStatusBanner() {
  const { tenantId } = useTenantContext();
  const [messages, setMessages] = useState<BannerMessage[]>([]);

  useEffect(() => {
    if (!tenantId) {
      setMessages([]);
      return;
    }

    let cancelled = false;

    const load = async () => {
      try {
        const [status, indexMeta] = await Promise.all([
          fetchLlmStatus(),
          fetchTenantIndexMetadata(tenantId),
        ]);
        if (cancelled) return;

        const next: BannerMessage[] = [
          ...getLlmHealthAlerts(status),
          ...(formatIndexBannerMessage(indexMeta) ? [formatIndexBannerMessage(indexMeta)!] : []),
        ];
        setMessages(next);
      } catch {
        if (!cancelled) setMessages([]);
      }
    };

    void load();
    const interval = setInterval(() => void load(), 60_000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [tenantId]);

  if (messages.length === 0) {
    return null;
  }

  return (
    <div className="shrink-0">
      {messages.map((msg, i) => (
        <BannerRow key={`${msg.variant}-${i}`} message={msg} />
      ))}
    </div>
  );
}
