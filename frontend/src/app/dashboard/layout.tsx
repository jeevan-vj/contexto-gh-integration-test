import { Sidebar } from "@/components/layout/sidebar";

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex h-screen w-full overflow-hidden bg-main-bg text-main-text">
      <Sidebar />
      <main className="flex min-w-0 flex-1 flex-col">
        {children}
      </main>
    </div>
  );
}
