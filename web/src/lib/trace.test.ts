import { describe, expect, it } from "vitest";
import { activityLine, asTrace, stepLabel, traceSummary } from "./trace";

const stage = (label: string, seq: number) => ({
  type: "stage" as const,
  stage: "x",
  label,
  seq,
  elapsed_ms: seq * 100,
});

describe("동작 과정", () => {
  it("한 줄: 최근 시작한 일, 그 뒤 끝난 단계는 '완료'", () => {
    expect(activityLine([])).toBe("답변을 준비하는 중");
    expect(activityLine([stage("의약품 정보를 찾는 중", 1)])).toBe("의약품 정보를 찾는 중");
    expect(
      activityLine([
        stage("a", 1),
        { type: "step", step_id: "retrieval_agent", agent: "Retriever", seq: 2, elapsed_ms: 1 },
      ]),
    ).toBe("의약품 검색 완료");
  });

  it("단계 이름·요약", () => {
    expect(stepLabel({ step_id: "모름", agent: "Some Agent" })).toBe("Some Agent");
    expect(asTrace({ steps: [] })).not.toBeNull();
    expect(asTrace("x")).toBeNull();
    expect(
      traceSummary({ steps: [{ step_id: "a", agent: "A", status: "success" }], duration_ms: 1500 }),
    ).toBe("1단계 · 1.5초");
    expect(traceSummary(null, [stage("a", 3)])).toBe("0.3초");
  });
});
