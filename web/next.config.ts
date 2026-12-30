import type { NextConfig } from "next";

// 브라우저는 /api/*를 같은 출처로 부르고, Next 서버가 백엔드로 넘긴다.
// 로그인 쿠키(member_session, SameSite=Lax)가 웹 주소의 1st-party 쿠키가 되어 Vercel에서도 그대로 동작한다.
const BACKEND_URL = (process.env.BACKEND_URL ?? "http://127.0.0.1:8001").replace(/\/$/, "");

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND_URL}/api/:path*` }];
  },
};

export default nextConfig;
