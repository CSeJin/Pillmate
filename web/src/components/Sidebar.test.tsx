import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const replace = vi.fn();
vi.mock("next/navigation", () => ({
  usePathname: () => "/graph",
  useRouter: () => ({ replace }),
}));
const logout = vi.fn().mockResolvedValue(undefined);
let auth: Record<string, unknown>;
vi.mock("@/lib/auth", () => ({ useAuth: () => auth }));
let chatList: Record<string, unknown> = { chats: [], activeId: null };
vi.mock("@/lib/chat-list", () => ({ useChatList: () => chatList }));

import { Sidebar } from "./Sidebar";

beforeEach(() => {
  auth = { status: "anonymous", member: null, logout };
  chatList = { chats: [], activeId: null };
});

describe("Sidebar", () => {
  it("메뉴 4개, 지금 화면 표시", () => {
    render(<Sidebar />);
    const nav = screen.getByRole("navigation", { name: "주 메뉴" });
    const labels = ["채팅", "상호작용 그래프 조회", "약국 조회", "건강 프로필"];
    for (const name of labels) expect(nav).toContainElement(screen.getByRole("link", { name }));
    expect(screen.queryByText("복약 일정")).toBeNull();
    expect(screen.getByRole("link", { name: "상호작용 그래프 조회" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("로그인 전에는 로그인·회원가입 링크", () => {
    render(<Sidebar />);
    expect(screen.getByRole("link", { name: "로그인 · 회원가입" })).toHaveAttribute(
      "href",
      "/login",
    );
  });

  it("로그인 뒤에는 이메일과 로그아웃", async () => {
    auth = {
      status: "authenticated",
      member: { id: "u", email: "me@example.com", csrf_token: "t" },
      logout,
    };
    render(<Sidebar />);
    expect(screen.getByText("me@example.com")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "로그아웃" }));
    expect(logout).toHaveBeenCalled();
    expect(replace).toHaveBeenCalledWith("/login");
  });

  it("채팅 아래 목록을 접고 편다", async () => {
    render(<Sidebar />);
    expect(screen.getByRole("link", { name: "+ 새 상담" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "상담 목록 접기" }));
    expect(screen.queryByRole("link", { name: "+ 새 상담" })).toBeNull();
  });

  it("채팅 아래에 새 상담 버튼과 지난 상담 목록 (#168)", () => {
    auth = { status: "authenticated", member: { email: "a@b.c" }, logout };
    chatList = { chats: [{ id: "c1", title: "70대인데 와파린 먹고 있…" }], activeId: "c1" };
    render(<Sidebar />);
    expect(screen.getByRole("link", { name: "+ 새 상담" })).toHaveAttribute("href", "/chat");
    const list = screen.getByRole("list", { name: "지난 상담" });
    expect(list.querySelector("a")).toHaveAttribute("href", "/chat?id=c1");
    expect(screen.getByRole("link", { name: "70대인데 와파린 먹고 있…" })).toBeVisible();
  });
});
