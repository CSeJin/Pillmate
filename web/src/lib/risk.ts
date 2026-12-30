import type { components } from "@/api/pillmate-api";

export type RiskLabel = components["schemas"]["DrugCheck"]["risk_label"];
export type RiskTone = "ban" | "high" | "moderate" | "unknown" | "ok";

/** 응답 risk_label → 색 토큰 이름(--risk-{tone}-fg/bg). Record라서 값이 늘면 타입 검사가 실패한다 */
export const RISK_TONE: Record<RiskLabel, RiskTone> = {
  금기: "ban",
  높음: "high",
  보통: "moderate",
  "확인 불가": "unknown",
  OK: "ok",
};

export const RISK_LABELS = Object.keys(RISK_TONE) as RiskLabel[];

export function riskStyle(label: RiskLabel): { color: string; background: string } {
  const tone = RISK_TONE[label];
  return { color: `var(--risk-${tone}-fg)`, background: `var(--risk-${tone}-bg)` };
}
