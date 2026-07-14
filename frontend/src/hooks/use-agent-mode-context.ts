"use client";

import { create } from "zustand";

import type { AgentMode } from "@/types";

type AgentModeState = {
  selectedAgentMode: AgentMode;
  setSelectedAgentMode: (mode: AgentMode) => void;
};

export const useAgentModeContext = create<AgentModeState>((set) => ({
  selectedAgentMode: "pipeline",
  setSelectedAgentMode: (selectedAgentMode) => set({ selectedAgentMode }),
}));
