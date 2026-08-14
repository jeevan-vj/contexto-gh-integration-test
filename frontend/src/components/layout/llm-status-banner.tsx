"use client";

import { useEffect, useState } from "react";
import { AlertCircle } from "lucide-react";

import { fetchLocalHealth } from "@/lib/api-client";
import { isDocumentVisible } from "@/lib/bootstrap-cache";
import { useTenantContext } from "@/hooks/use-tenant-context";
import { formatLocalHealthMessages, type BannerMessage } from "@/lib/llm-health";

const variantStyles: Record<BannerMessage["variant"], string> = {
  error: "border-red-500/40 bg-red-950/40 text-red-100",
  warning: "border-amber-500/40 bg-amber-950/40 text-amber-100",
  info: "border-sky-500/30 bg-sky-950/30 text-sky-100",
};

function BannerRow({ message }: { message: BannerMessage }) {
  return (
    <div
      className={`flex items-start gap-2 border-b px-4 py-2 text-sm ${variantStyles[message.variant]}`}
      role={message.variant === "error" ? "alert" : "status"}
    >
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <p>{message.text}</p>
    </div>
  );
}

export function LlmStatusBanner() {
  const { tenantId, projectId } = useTenantContext();
  const [messages, setMessages] = useState<BannerMessage[]>([]);

  useEffect(() => {
    if (!tenantId) {
      setMessages([]);
      return;
    }

    let cancelled = false;

    const load = async () => {
      if (!isDocumentVisible()) return;
      try {
        const report = await fetchLocalHealth(tenantId, projectId);
        if (cancelled) return;
        const next = formatLocalHealthMessages(report);
        setMessages(next);
      } catch {
        if (!cancelled) setMessages([]);
      }
    };

    void load();
    const interval = window.setInterval(() => void load(), 60_000);
    const onVisibilityChange = () => {
      if (isDocumentVisible()) void load();
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      cancelled = true;
      clearInterval(interval);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [tenantId, projectId]);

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
