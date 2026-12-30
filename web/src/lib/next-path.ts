/** 로그인 뒤 돌아갈 경로. 같은 사이트 안의 경로만 허용한다 (//evil.com 같은 외부 이동 막기) */
export function safeNext(next: string | null | undefined, fallback = "/chat"): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\"))
    return fallback;
  if (next === "/login" || next.startsWith("/login?")) return fallback;
  return next;
}
