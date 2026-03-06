"use client";

const CATEGORIES = [
  { id: "", label: "All" },
  { id: "developer", label: "Developer" },
  { id: "communication", label: "Communication" },
  { id: "docs", label: "Docs" },
  { id: "project_mgmt", label: "Project Mgmt" },
];

interface CategoryFilterProps {
  selected: string;
  onSelect: (category: string) => void;
}

export function CategoryFilter({ selected, onSelect }: CategoryFilterProps) {
  return (
    <div className="flex gap-1.5 flex-wrap">
      {CATEGORIES.map((cat) => (
        <button
          key={cat.id}
          onClick={() => onSelect(cat.id)}
          className={`rounded-full px-3 py-1 text-xs font-medium transition-colors ${
            selected === cat.id
              ? "bg-accent text-white"
              : "bg-input-bg text-sidebar-text-muted hover:bg-sidebar-hover hover:text-main-text"
          }`}
        >
          {cat.label}
        </button>
      ))}
    </div>
  );
}
