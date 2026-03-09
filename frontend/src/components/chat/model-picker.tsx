"use client";

import { useState, useRef, useEffect } from "react";
import { ChevronDown, Cpu } from "lucide-react";

import { useModelContext } from "@/hooks/use-model-context";

const PROVIDER_COLORS: Record<string, string> = {
  openai: "bg-emerald-600/20 text-emerald-400",
  ollama: "bg-blue-600/20 text-blue-400",
  anthropic: "bg-orange-600/20 text-orange-400",
  azure_openai: "bg-sky-600/20 text-sky-400",
  bedrock: "bg-amber-600/20 text-amber-400",
  gemini: "bg-violet-600/20 text-violet-400",
  groq: "bg-rose-600/20 text-rose-400",
  generic_openai: "bg-gray-600/20 text-gray-400",
};

const PROVIDER_LABELS: Record<string, string> = {
  openai: "OpenAI",
  ollama: "Ollama",
  anthropic: "Anthropic",
  azure_openai: "Azure",
  bedrock: "Bedrock",
  gemini: "Gemini",
  groq: "Groq",
  generic_openai: "Custom",
};

export function ModelPicker() {
  const { selectedModelId, availableModels, setSelectedModel } = useModelContext();
  const [isOpen, setIsOpen] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);

  const selectedModel = availableModels.find((m) => m.id === selectedModelId);

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setIsOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  if (availableModels.length === 0) {
    return null;
  }

  const groupedModels = availableModels.reduce(
    (acc, model) => {
      if (!acc[model.provider]) {
        acc[model.provider] = [];
      }
      acc[model.provider].push(model);
      return acc;
    },
    {} as Record<string, typeof availableModels>
  );

  const providerOrder = [
    "ollama",
    "openai",
    "anthropic",
    "gemini",
    "groq",
    "azure_openai",
    "bedrock",
    "generic_openai",
  ];

  const sortedProviders = Object.keys(groupedModels).sort(
    (a, b) => providerOrder.indexOf(a) - providerOrder.indexOf(b)
  );

  return (
    <div ref={dropdownRef} className="relative">
      <button
        type="button"
        onClick={() => setIsOpen(!isOpen)}
        className="flex items-center gap-1.5 rounded-lg bg-sidebar-hover/50 border border-sidebar-border/50 px-2.5 py-1.5 text-xs text-sidebar-text hover:bg-sidebar-hover transition-colors"
      >
        <Cpu size={14} className="text-sidebar-text-muted" />
        <span className="max-w-[140px] truncate">
          {selectedModel?.model.split("/").pop()?.split(":")[0] || "Select model"}
        </span>
        {selectedModel && (
          <span
            className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${PROVIDER_COLORS[selectedModel.provider] || "bg-gray-600/20 text-gray-400"}`}
          >
            {PROVIDER_LABELS[selectedModel.provider] || selectedModel.provider}
          </span>
        )}
        <ChevronDown
          size={14}
          className={`text-sidebar-text-muted transition-transform ${isOpen ? "rotate-180" : ""}`}
        />
      </button>

      {isOpen && (
        <div className="absolute bottom-full left-0 mb-2 w-64 rounded-lg bg-sidebar-bg border border-sidebar-border shadow-xl z-50 overflow-hidden">
          <div className="max-h-72 overflow-y-auto py-1">
            {sortedProviders.map((provider) => (
              <div key={provider}>
                <div className="px-3 py-1.5 text-[10px] font-semibold text-sidebar-text-muted uppercase tracking-wider bg-sidebar-hover/30">
                  {PROVIDER_LABELS[provider] || provider}
                </div>
                {groupedModels[provider].map((model) => (
                  <button
                    key={model.id}
                    type="button"
                    onClick={() => {
                      setSelectedModel(model.id);
                      setIsOpen(false);
                    }}
                    className={`w-full flex items-center gap-2 px-3 py-2 text-left text-sm hover:bg-sidebar-hover transition-colors ${
                      model.id === selectedModelId
                        ? "bg-sidebar-hover text-sidebar-text"
                        : "text-sidebar-text-muted"
                    }`}
                  >
                    <span className="flex-1 truncate">
                      {model.model.split("/").pop()?.split(":")[0]}
                    </span>
                    {model.is_default && (
                      <span className="text-[10px] text-sidebar-text-muted bg-sidebar-border/50 rounded px-1.5 py-0.5">
                        default
                      </span>
                    )}
                  </button>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
