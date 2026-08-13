"use client";

import {
  BookOpen,
  Building2,
  FileText,
  Github,
  HardDrive,
  Layout,
  MessageSquare,
} from "lucide-react";

const iconMap: Record<string, React.ReactNode> = {
  github: <Github size={24} />,
  slack: <MessageSquare size={24} />,
  jira: <Layout size={24} />,
  confluence: <BookOpen size={24} />,
  azure_devops: <Layout size={24} />,
  sharepoint: <Building2 size={24} />,
  teams: <MessageSquare size={24} />,
  onenote: <BookOpen size={24} />,
  notion: <FileText size={24} />,
  google_drive: <HardDrive size={24} />,
};

const colorMap: Record<string, string> = {
  github: "bg-gray-800",
  slack: "bg-purple-600",
  jira: "bg-blue-600",
  confluence: "bg-blue-500",
  azure_devops: "bg-sky-700",
  sharepoint: "bg-teal-700",
  teams: "bg-indigo-700",
  onenote: "bg-purple-700",
  notion: "bg-gray-700",
  google_drive: "bg-green-600",
};

export function ConnectorIcon({ icon, size = "md" }: { icon: string; size?: "sm" | "md" | "lg" }) {
  const sizeClasses = {
    sm: "h-8 w-8",
    md: "h-10 w-10",
    lg: "h-12 w-12",
  };

  return (
    <div
      className={`${sizeClasses[size]} ${colorMap[icon] || "bg-gray-600"} flex items-center justify-center rounded-lg text-white shrink-0`}
    >
      {iconMap[icon] || <FileText size={size === "sm" ? 16 : 24} />}
    </div>
  );
}
