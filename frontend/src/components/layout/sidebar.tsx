"use client";

import { useState } from "react";
import Link from "next/link";
import { MessageSquare, Plus, Search, Settings, PanelLeftClose, PanelLeftOpen, Database, User, FileText } from "lucide-react";
import { ContextSelector } from "@/components/layout/context-selector";

export function Sidebar() {
  const [isCollapsed, setIsCollapsed] = useState(false);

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
          <Link
            href="/dashboard"
            className={`flex items-center rounded-md p-2 text-sm transition-colors hover:bg-sidebar-hover ${
              isCollapsed ? "justify-center" : "gap-3"
            }`}
            title="New Chat"
          >
            <Plus size={18} />
            {!isCollapsed && <span>New chat</span>}
          </Link>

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

        {/* Recent Chats (Placeholder for now) */}
        {!isCollapsed && (
          <div className="mt-6 p-2">
            <div className="mb-2 px-2 text-xs font-semibold uppercase text-sidebar-text-muted">
              Your chats
            </div>
            <div className="space-y-1">
              <button className="flex w-full items-center gap-2 rounded-md px-2 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover hover:text-sidebar-text">
                <MessageSquare size={16} />
                <span className="truncate">Sample chat history</span>
              </button>
              <button className="flex w-full items-center gap-2 rounded-md px-2 py-2 text-sm text-sidebar-text-muted hover:bg-sidebar-hover hover:text-sidebar-text">
                <MessageSquare size={16} />
                <span className="truncate">Another conversation</span>
              </button>
            </div>
          </div>
        )}
      </div>

      {/* User Profile Area */}
      <div className="mt-auto border-t border-sidebar-border p-2">
        <button
          className={`flex w-full items-center rounded-md p-2 text-sm transition-colors hover:bg-sidebar-hover ${
            isCollapsed ? "justify-center" : "gap-3"
          }`}
        >
          <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-blue-600 text-white">
            <User size={14} />
          </div>
          {!isCollapsed && (
            <div className="flex flex-1 items-center justify-between">
              <span className="font-medium">User Profile</span>
              <Settings size={16} className="text-sidebar-text-muted" />
            </div>
          )}
        </button>
      </div>
    </aside>
  );
}
