"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Plus, Search, LogOut, PanelLeftClose, PanelLeftOpen, Database, User, FileText, Plug, Bot, CalendarClock } from "lucide-react";
import { ContextSelector } from "@/components/layout/context-selector";
import { ChatHistory } from "@/components/layout/chat-history";
import { useChatSessionStore } from "@/hooks/use-chat-session-store";
import { useTenantContext } from "@/hooks/use-tenant-context";
import { signOut } from "@/lib/auth";
import { clearBootstrapCache } from "@/lib/bootstrap-cache";

export function Sidebar() {
  const [isCollapsed, setIsCollapsed] = useState(false);
  const router = useRouter();
  const { tenantId, projectId, scopeMode } = useTenantContext();
  const { createSession, clearCurrentSession } = useChatSessionStore();
  const resetTenant = useTenantContext((state) => state.reset);

  const handleSignOut = () => {
    clearBootstrapCache();
    signOut();
    resetTenant();
    clearCurrentSession();
    router.push("/login");
  };

  const handleNewChat = async () => {
    clearCurrentSession();
    if (scopeMode === "all_authorized") {
      await createSession(null, null, "all_authorized");
    } else if (tenantId) {
      await createSession(tenantId, projectId, "scoped");
    }
    router.push("/dashboard");
  };

  return (
    <aside
      className={`flex h-full flex-col bg-sidebar-bg text-sidebar-text transition-all duration-300 ${
        isCollapsed ? "w-16" : "w-64"
      }`}
    >
      {/* Top Header */}
      <div className="flex items-center justify-between p-3">
        <div className="flex items-center gap-2">
          {!isCollapsed && (
            <Link
              href="/dashboard"
              className="flex items-center gap-2 rounded-md px-2 py-1.5 hover:bg-sidebar-hover flex-1 transition-colors"
            >
              <div className="flex h-6 w-6 items-center justify-center rounded-full bg-white text-black">
                <span className="text-xs font-bold">C</span>
              </div>
              <span className="font-semibold text-sm">Contexto</span>
            </Link>
          )}
        </div>
        <button
          onClick={() => setIsCollapsed(!isCollapsed)}
          className="rounded-md p-1.5 text-sidebar-text-muted hover:bg-sidebar-hover hover:text-sidebar-text transition-colors"
          title={isCollapsed ? "Expand sidebar" : "Close sidebar"}
        >
          {isCollapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
        </button>
      </div>

      <div className="flex-1 overflow-y-auto overflow-x-hidden">
        {/* Navigation Actions */}
        <div className="p-2 space-y-1">
          <button
            onClick={handleNewChat}
            className={`flex w-full items-center rounded-md p-2 text-sm transition-colors hover:bg-sidebar-hover ${
              isCollapsed ? "justify-center" : "gap-3"
            }`}
            title="New Chat"
          >
            <Plus size={18} />
            {!isCollapsed && <span>New chat</span>}
          </button>

          <Link
            href="/dashboard/ingest"
            className={`flex items-center rounded-md p-2 text-sm transition-colors hover:bg-sidebar-hover ${
              isCollapsed ? "justify-center" : "gap-3"
            }`}
            title="Ingestion"
          >
            <Database size={18} />
            {!isCollapsed && <span>Ingestion</span>}
          </Link>

          <Link
            href="/dashboard/documents"
            className={`flex items-center rounded-md p-2 text-sm transition-colors hover:bg-sidebar-hover ${
              isCollapsed ? "justify-center" : "gap-3"
            }`}
            title="Documents"
          >
            <FileText size={18} />
            {!isCollapsed && <span>Documents</span>}
          </Link>

          <Link
            href="/dashboard/connectors"
            className={`flex items-center rounded-md p-2 text-sm transition-colors hover:bg-sidebar-hover ${
              isCollapsed ? "justify-center" : "gap-3"
            }`}
            title="Connectors"
          >
            <Plug size={18} />
            {!isCollapsed && <span>Connectors</span>}
          </Link>

          <Link
            href="/dashboard/automations"
            className={`flex items-center rounded-md p-2 text-sm transition-colors hover:bg-sidebar-hover ${
              isCollapsed ? "justify-center" : "gap-3"
            }`}
            title="Automations"
          >
            <Bot size={18} />
            {!isCollapsed && <span>Automations</span>}
          </Link>

          <Link
            href="/dashboard/briefings"
            className={`flex items-center rounded-md p-2 text-sm transition-colors hover:bg-sidebar-hover ${
              isCollapsed ? "justify-center" : "gap-3"
            }`}
            title="Briefings"
          >
            <CalendarClock size={18} />
            {!isCollapsed && <span>Briefings</span>}
          </Link>

          <button
            className={`flex w-full items-center rounded-md p-2 text-sm transition-colors hover:bg-sidebar-hover ${
              isCollapsed ? "justify-center" : "gap-3"
            }`}
            title="Search"
          >
            <Search size={18} />
            {!isCollapsed && <span>Search</span>}
          </button>
        </div>

        {/* Projects / Context */}
        {!isCollapsed && (
          <div className="mt-4">
            <ContextSelector isCollapsed={isCollapsed} />
          </div>
        )}

        {/* Chat History */}
        {!isCollapsed && (
          <div className="mt-6">
            <ChatHistory />
          </div>
        )}
      </div>

      <div className="mt-auto border-t border-sidebar-border p-2">
        <button
          type="button"
          onClick={handleSignOut}
          className={`flex w-full items-center rounded-md p-2 text-sm transition-colors hover:bg-sidebar-hover ${
            isCollapsed ? "justify-center" : "gap-3"
          }`}
          title="Sign out"
        >
          <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-blue-600 text-white">
            <User size={14} />
          </div>
          {!isCollapsed && (
            <div className="flex flex-1 items-center justify-between">
              <span className="font-medium">Sign out</span>
              <LogOut size={16} className="text-sidebar-text-muted" />
            </div>
          )}
        </button>
      </div>
    </aside>
  );
}
