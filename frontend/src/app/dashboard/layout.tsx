import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { Sidebar } from "@/components/layout/sidebar";
import { LlmStatusBanner } from "@/components/layout/llm-status-banner";
import { PersonaSettings } from "@/components/layout/persona-settings";
import { RequireAuth } from "@/components/layout/require-auth";
import { TenantHydrator } from "@/components/layout/tenant-hydrator";
import { SESSION_COOKIE, dashboardLoginRedirect } from "@/lib/auth-route";
import { DashboardBootstrapProvider } from "@/providers/dashboard-bootstrap-provider";

export default async function DashboardLayout({ children }: { children: React.ReactNode }) {
  const jar = await cookies();
  const target = dashboardLoginRedirect("/dashboard", Boolean(jar.get(SESSION_COOKIE)?.value));
  if (target) {
    redirect(target);
  }

  return (
    <DashboardBootstrapProvider>
      <RequireAuth>
        <TenantHydrator />
        <div className="flex h-screen w-full overflow-hidden bg-main-bg text-main-text">
          <Sidebar />
          <main className="flex min-w-0 flex-1 flex-col">
            <LlmStatusBanner />
            <PersonaSettings />
            {children}
          </main>
        </div>
      </RequireAuth>
    </DashboardBootstrapProvider>
  );
}
