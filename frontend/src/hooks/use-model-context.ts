"use client";

import { create } from "zustand";

import type { ModelOption } from "@/types";

type ModelState = {
  selectedModelId: string | null;
  availableModels: ModelOption[];
  setSelectedModel: (id: string | null) => void;
  setAvailableModels: (models: ModelOption[]) => void;
};

export const useModelContext = create<ModelState>((set) => ({
  selectedModelId: null,
  availableModels: [],
  setSelectedModel: (selectedModelId) => set({ selectedModelId }),
  setAvailableModels: (availableModels) => {
    const defaultModel = availableModels.find((m) => m.is_default);
    set({
      availableModels,
      selectedModelId: defaultModel?.id ?? availableModels[0]?.id ?? null,
    });
  },
}));
