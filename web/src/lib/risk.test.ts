import { describe, expect, it } from "vitest";
import { RISK_LABELS, RISK_TONE, riskStyle } from "./risk";

describe("위험도 색", () => {
  it("응답 risk_label 5개를 모두 다룬다", () => {
    expect(RISK_LABELS).toEqual(["금기", "높음", "보통", "확인 불가", "OK"]);
    expect(new Set(Object.values(RISK_TONE)).size).toBe(5);
  });

  it("토큰 변수로 바꾼다", () => {
    expect(riskStyle("금기")).toEqual({
      color: "var(--risk-ban-fg)",
      background: "var(--risk-ban-bg)",
    });
  });
});
