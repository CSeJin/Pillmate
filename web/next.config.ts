import type { NextConfig } from "next";

// 브라우저는 /api/*를 같은 출처로 부르고, Next 서버가 백엔드로 넘긴다.
// 로그인 쿠키(member_session, SameSite=Lax)가 웹 주소의 1st-party 쿠키가 되어 Vercel에서도 그대로 동작한다.
const BACKEND_URL = (process.env.BACKEND_URL ?? "http://127.0.0.1:8001").replace(/\/$/, "");

export const REMOVED_ROUTES = ["/schedule", "/schedule/:path*"];

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  experimental: {
    // /api 프록시 시간 제한. 기본 30초면 상담(백엔드 한도 120초)이 끝나기 전에 끊겨 "socket hang up"이 된다 (#168)
    proxyTimeout: 130_000,
  },
  // 없앤 화면 주소는 메인으로 (복약 일정: 일반의약품 설명만으로 일정을 정할 수 없어 두지 않음)
  async redirects() {
    return REMOVED_ROUTES.map((source) => ({ source, destination: "/", permanent: false }));
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND_URL}/api/:path*` }];
  },
};

export default nextConfig;
