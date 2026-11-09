"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { SignInRequired } from "@/components/layout/sign-in-required";
import { getToken } from "@/lib/auth";

export function RequireAuth({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [allowed, setAllowed] = useState<boolean | null>(null);

  useEffect(() => {
    const ok = Boolean(getToken());
    setAllowed(ok);
    if (!ok) {
      router.replace("/login");
    }
  }, [router]);

  if (allowed === false) {
    return <SignInRequired />;
  }
  return children;
}
