import { NextResponse, type NextRequest } from "next/server";

/** 로그인 쿠키 이름 (backend/services/auth.py COOKIE) */
export const SESSION_COOKIE = "member_session";

/**
 * 낙관적 확인: 쿠키가 없으면 로그인 화면으로. 쿠키가 있어도 만료됐을 수 있으므로
 * 실제 확인은 화면의 RequireAuth(/api/auth/me)가 한다.
 */
export function proxy(request: NextRequest) {
  if (request.cookies.has(SESSION_COOKIE)) return NextResponse.next();
  const url = request.nextUrl.clone();
  url.pathname = "/login";
  url.search = `?next=${encodeURIComponent(request.nextUrl.pathname + request.nextUrl.search)}`;
  return NextResponse.redirect(url);
}

// 정적 값이어야 한다. src/lib/nav.ts NAV_ITEMS와 같은지는 nav.test.ts가 확인
export const config = {
  matcher: ["/chat/:path*", "/graph/:path*", "/pharmacy/:path*", "/profile/:path*"],
};
