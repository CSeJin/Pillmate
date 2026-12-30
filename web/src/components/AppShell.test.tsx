import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

vi.mock("./Sidebar", () => ({ Sidebar: () => <div>메뉴 내용</div> }));
vi.mock("@/lib/chat-list", () => ({
  ChatListProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

import { AppShell } from "./AppShell";

describe("AppShell", () => {
  it("메뉴는 닫힌 채 시작하고 + 버튼으로 열고 닫는다", async () => {
    render(<AppShell>본문</AppShell>);
    const button = screen.getByRole("button", { name: "메뉴 열기" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("메뉴 내용").closest("aside")).not.toBeVisible();

    await userEvent.click(button);
    expect(screen.getByRole("button", { name: "메뉴 닫기" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByText("메뉴 내용").closest("aside")).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "메뉴 닫기" }));
    expect(screen.getByRole("button", { name: "메뉴 열기" })).toBeInTheDocument();
  });
});
