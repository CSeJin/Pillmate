import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));
const login = vi.fn().mockResolvedValue(undefined);
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ status: "anonymous", login }) }));

import { SignupForm } from "./SignupForm";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const fetchMock = vi.fn<typeof fetch>();
const POLICIES = {
  version: "demo-2026-11-27",
  demo: true,
  policies: { terms: "약관 문장", privacy: "개인정보 문장", health_data: "건강정보 문장" },
};

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  replace.mockReset();
  login.mockClear();
});
afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

async function fill(password = "pillmate1234", confirm = password) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("이메일"), "new@test.com");
  await user.type(screen.getByLabelText(/^비밀번호 \(/), password);
  await user.type(screen.getByLabelText("비밀번호 확인"), confirm);
  return user;
}

describe("회원가입", () => {
  it("약관 3종을 모두 동의해야 가입, 가입 뒤 로그인하고 건강 프로필로", async () => {
    fetchMock.mockImplementation(async (input) =>
      String(input) === "/api/auth/policies"
        ? json(200, POLICIES)
        : json(201, { id: "u1", email: "new@test.com" }),
    );
    render(<SignupForm />);
    expect(await screen.findByText("건강정보 문장")).toBeVisible();
    const user = await fill();
    const submit = screen.getByRole("button", { name: "회원가입" });
    expect(submit).toBeDisabled();
    await user.click(screen.getByLabelText("이용약관에 동의합니다"));
    expect(submit).toBeDisabled();
    await user.click(screen.getByLabelText("모두 동의"));
    expect(submit).toBeEnabled();
    await user.click(submit);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/profile?welcome=1"));
    const body = JSON.parse(
      String(fetchMock.mock.calls.find(([p]) => p === "/api/auth/signup")![1]!.body),
    );
    expect(body.consents).toEqual({
      terms: "demo-2026-11-27",
      privacy: "demo-2026-11-27",
      health_data: "demo-2026-11-27",
    });
    expect(login).toHaveBeenCalledWith("new@test.com", "pillmate1234");
  });

  it("비밀번호 규칙·확인 불일치 안내, 이미 가입된 이메일(409)", async () => {
    fetchMock.mockImplementation(async (input) =>
      String(input) === "/api/auth/policies"
        ? json(200, POLICIES)
        : json(409, { detail: "중복 데이터 또는 변경 충돌입니다." }),
    );
    render(<SignupForm />);
    await screen.findByText("약관 문장");
    let user = await fill("short", "short");
    expect(screen.getByText("비밀번호는 10자 이상이어야 합니다.")).toBeVisible();
    await user.clear(screen.getByLabelText(/^비밀번호 \(/));
    await user.type(screen.getByLabelText(/^비밀번호 \(/), "pillmate1234");
    await user.clear(screen.getByLabelText("비밀번호 확인"));
    await user.type(screen.getByLabelText("비밀번호 확인"), "pillmate9999");
    expect(screen.getByText("비밀번호가 서로 다릅니다.")).toBeVisible();
    await user.clear(screen.getByLabelText("비밀번호 확인"));
    user = userEvent.setup();
    await user.type(screen.getByLabelText("비밀번호 확인"), "pillmate1234");
    await user.click(screen.getByLabelText("모두 동의"));
    await user.click(screen.getByRole("button", { name: "회원가입" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("이미 가입된 이메일입니다");
    expect(login).not.toHaveBeenCalled();
  });
});
