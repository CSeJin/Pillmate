// @vitest-environment node
import { describe, expect, it } from "vitest";
import { NextRequest } from "next/server";
import { config, proxy, SESSION_COOKIE } from "@/proxy";
import { NAV_ITEMS } from "./nav";

describe("메뉴와 로그인 보호 경로", () => {
  it("메뉴 4개가 모두 보호 경로 (복약 일정 없음)", () => {
    expect(NAV_ITEMS.map((x) => x.href)).toEqual(["/chat", "/graph", "/pharmacy", "/profile"]);
    expect(config.matcher).toEqual(NAV_ITEMS.map((x) => `${x.href}/:path*`));
  });

  it("쿠키가 없으면 돌아올 경로와 함께 로그인 화면으로", () => {
    const res = proxy(new NextRequest("http://localhost:3000/graph?drug=1"));
    expect(res.status).toBe(307);
    expect(res.headers.get("location")).toBe(
      "http://localhost:3000/login?next=%2Fgraph%3Fdrug%3D1",
    );
  });

  it("쿠키가 있으면 통과", () => {
    const req = new NextRequest("http://localhost:3000/chat", {
      headers: { cookie: `${SESSION_COOKIE}=abc` },
    });
    expect(proxy(req).headers.get("x-middleware-next")).toBe("1");
  });
});
