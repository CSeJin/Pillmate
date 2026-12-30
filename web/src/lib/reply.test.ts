import { describe, expect, it } from "vitest";
import { HIGH, ds, reply } from "@/components/chat/fixtures";
import { autoNavigateHref, findingTag, graphHref, needsReviewBadge, replyGraphHref } from "./reply";

const graphAction = {
  kind: "interactions" as const,
  view: "graph" as const,
  auto_navigate: true,
  cited_products: HIGH.cited_products,
};

describe("자동 이동", () => {
  it("그래프를 직접 요청한 답변(navigation)만 바로 이동한다", () => {
    const asked = reply({
      data_sources: ds({
        drug_check: HIGH,
        navigation: { target: "interaction_graph_page", drug_names: ["와파린", "이부프로펜"] },
      }),
      action: graphAction,
    });
    expect(autoNavigateHref(asked)).toMatch(/^\/graph\?ids=198700001%2C197700120/);
  });

  it("상호작용 질문은 auto_navigate가 와도 이동하지 않고 버튼만 준다", () => {
    const check = reply({ data_sources: ds({ drug_check: HIGH }), action: graphAction });
    expect(autoNavigateHref(check)).toBeNull();
    expect(replyGraphHref(check)).not.toBeNull();
  });

  it("약국: 장소 없이 찾을 때만 이동", () => {
    const action = {
      kind: "pharmacies" as const,
      auto_navigate: true,
      cited_products: [],
      search_mode: "current_location" as const,
      auto_search: true,
      query: "",
    };
    const here = reply({
      data_sources: ds({ navigation: { target: "pharmacy_page", drug_names: [] } }),
      action,
    });
    expect(autoNavigateHref(here)).toBe("/pharmacy?mode=current_location&auto=1");
    const there = reply({
      data_sources: ds({}),
      action: { ...action, search_mode: "query", query: "강남역" },
    });
    expect(autoNavigateHref(there)).toBeNull();
  });
});

describe("도우미", () => {
  it("graphHref: 제품도 없고 약이 하나면 링크 없음", () => {
    expect(graphHref([], ["와파린"])).toBeNull();
    expect(graphHref([], ["와파린", "아스피린"])).toBe(
      "/graph?names=%EC%99%80%ED%8C%8C%EB%A6%B0%2C%EC%95%84%EC%8A%A4%ED%94%BC%EB%A6%B0",
    );
  });

  it("findingTag·신뢰도 배지", () => {
    const f = HIGH.findings[0];
    expect(findingTag({ ...f, level: "ban" })).toBe("병용금기");
    expect(findingTag(f)).toBe("병용 주의·높음");
    expect(findingTag({ ...f, severity: "moderate" })).toBe("병용 주의");
    expect(
      ["reviewed", "high", null, "medium", "low"].map((c) =>
        needsReviewBadge({ ...f, confidence: c as never }),
      ),
    ).toEqual([false, false, false, true, true]);
  });
});
