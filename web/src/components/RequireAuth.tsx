"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { useAuth } from "@/lib/auth";

/** 로그인 확인(/api/auth/me)이 끝날 때까지 화면을 그리지 않고, 익명이면 로그인 화면으로 보낸다 */
export function RequireAuth({ children }: { children: React.ReactNode }) {
  const { status } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (status === "anonymous") router.replace(`/login?next=${encodeURIComponent(pathname)}`);
  }, [status, router, pathname]);

  if (status !== "authenticated") {
    return (
      <p role="status" aria-live="polite" style={{ padding: "var(--space-6)" }}>
        로그인 확인 중…
      </p>
    );
  }
  return <>{children}</>;
}
