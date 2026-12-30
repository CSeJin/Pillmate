import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CAUTION } from "@/lib/copy";
import Home from "./page";

describe("메인 화면", () => {
  it("로고, 소개, 상담 시작 버튼, 주의 문구", () => {
    render(<Home />);
    expect(screen.getByRole("heading", { level: 1, name: "Pillmate" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "상담 시작하기" })).toHaveAttribute("href", "/chat");
    expect(screen.getByRole("complementary", { name: "주의" })).toHaveTextContent(CAUTION);
    expect(CAUTION).toContain("119");
  });
});
