import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const replace = vi.fn();
let search = new URLSearchParams();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => search,
}));
const adopt = vi.fn();
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ adopt }) }));

import { KakaoSignupForm } from "./KakaoSignupForm";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const fetchMock = vi.fn<typeof fetch>();
const POLICIES = {
  version: "demo-2026-12-31",
  demo: true,
  policies: { terms: "약관", privacy: "개인정보", health_data: "건강정보" },
};

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  replace.mockReset();
  adopt.mockReset();
  search = new URLSearchParams();
});
afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

describe("카카오 첫 가입 (#182)", () => {
  it("대기 정보 조회가 서버 오류면 만료가 아니라 오류 문장", async () => {
    fetchMock.mockImplementation(async (input) =>
      String(input) === "/api/auth/policies"
        ? json(200, POLICIES)
        : json(503, { detail: "회원 DB를 사용할 수 없습니다." }),
    );
    render(<KakaoSignupForm />);
    expect(await screen.findByText("회원 DB를 사용할 수 없습니다.")).toBeVisible();
    expect(screen.queryByRole("link", { name: "카카오로 다시 시작하기" })).toBeNull();
  });

  it("동의 3종 뒤에만 가입, 받은 세션을 쓰고 건강 프로필로", async () => {
    const member = { id: "u1", email: null, display_name: "길동", csrf_token: "c" };
    fetchMock.mockImplementation(async (input) => {
      const path = String(input);
      if (path === "/api/auth/kakao/pending") return json(200, { display_name: "길동" });
      if (path === "/api/auth/policies") return json(200, POLICIES);
      return json(201, member);
    });
    render(<KakaoSignupForm />);
    expect(await screen.findByText(/길동님/)).toBeVisible();
    const submit = screen.getByRole("button", { name: "동의하고 시작하기" });
    expect(submit).toBeDisabled();
    const user = userEvent.setup();
    await user.click(await screen.findByLabelText("모두 동의"));
    await user.click(submit);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/profile?welcome=1"));
    expect(adopt).toHaveBeenCalledWith(member);
    const call = fetchMock.mock.calls.find(([p]) => p === "/api/auth/kakao/signup")!;
    expect(JSON.parse(String(call[1]!.body)).consents).toEqual({
      terms: "demo-2026-12-31",
      privacy: "demo-2026-12-31",
      health_data: "demo-2026-12-31",
    });
  });

  it("대기 정보가 만료되면 다시 시작 버튼", async () => {
    search = new URLSearchParams("next=/graph");
    fetchMock.mockImplementation(async (input) =>
      String(input) === "/api/auth/policies" ? json(200, POLICIES) : json(404, { detail: "만료" }),
    );
    render(<KakaoSignupForm />);
    const again = await screen.findByRole("link", { name: "카카오로 다시 시작하기" });
    expect(again).toHaveAttribute("href", "/api/auth/kakao/start?next=%2Fgraph");
  });
});
