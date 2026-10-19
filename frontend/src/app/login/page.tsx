"use client";

import { FormEvent, Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";

import { setToken } from "@/lib/auth";
import { clearBootstrapCache } from "@/lib/bootstrap-cache";
import { useTenantContext } from "@/hooks/use-tenant-context";

const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

function beginAuthenticatedSession(token: string) {
  setToken(token);
  useTenantContext.getState().reset();
  clearBootstrapCache();
}

export default function LoginPage() {
  return (
    <Suspense fallback={<main className="mx-auto mt-24 w-full max-w-md" />}>
      <LoginForm />
    </Suspense>
  );
}

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [oidcLoginUrl, setOidcLoginUrl] = useState<string | null>(null);

  useEffect(() => {
    const code = searchParams.get("code");
    if (code) {
      fetch(`${apiBase}/api/auth/oidc/exchange`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code }),
      })
        .then(async (response) => {
          if (!response.ok) {
            throw new Error("SSO sign-in failed");
          }
          const data = (await response.json()) as { access_token: string };
          beginAuthenticatedSession(data.access_token);
          router.replace("/dashboard");
        })
        .catch(() => {
          setError("SSO sign-in failed. Please retry from your identity provider.");
        });
      return;
    }
    fetch(`${apiBase}/api/auth/oidc/config`)
      .then((r) => r.json())
      .then((data: { enabled?: boolean; login_url?: string }) => {
        if (data.enabled && data.login_url) {
          setOidcLoginUrl(`${apiBase}${data.login_url}`);
        }
      })
      .catch(() => {});
  }, [searchParams, router]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError("");

    const response = await fetch(`${apiBase}/api/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });

    if (!response.ok) {
      setError("Invalid credentials");
      return;
    }

    const data = (await response.json()) as { access_token: string };
    beginAuthenticatedSession(data.access_token);
    router.push("/dashboard");
  }

  return (
    <main className="mx-auto mt-24 w-full max-w-md rounded border border-slate-200 bg-white p-6">
      <h1 className="mb-4 text-xl font-semibold">Login</h1>
      <form className="space-y-3" onSubmit={onSubmit}>
        <input className="w-full rounded border border-slate-300 px-3 py-2 text-sm" placeholder="Email" value={email} onChange={(e) => setEmail(e.target.value)} />
        <input className="w-full rounded border border-slate-300 px-3 py-2 text-sm" placeholder="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
        <button className="w-full rounded bg-slate-900 px-4 py-2 text-sm text-white" type="submit">Sign in</button>
      </form>
      {oidcLoginUrl ? (
        <a
          href={oidcLoginUrl}
          className="mt-3 block w-full rounded border border-slate-300 px-4 py-2 text-center text-sm text-slate-700 hover:bg-slate-50"
        >
          Sign in with SSO
        </a>
      ) : null}
      {error ? <p className="mt-3 text-sm text-red-600">{error}</p> : null}
    </main>
  );
}
