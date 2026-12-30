import { describe, expect, it } from "vitest";
import { edgeCategory, parseGraphParams, type GraphEdge } from "./graph";

const edge = (over: Partial<GraphEdge>): GraphEdge => ({
  id: "e",
  source: "a",
  target: "b",
  kind: "interaction",
  type: "label_caution",
  ...over,
});

describe("그래프 도우미", () => {
  it("간선 종류: 병용금기 / 주의·높음 / 주의 / 계열(점선) / 중복 / 구조", () => {
    expect(edgeCategory(edge({ type: "contraindication", level: "ban" }))).toBe("ban");
    expect(edgeCategory(edge({ severity: "high" }))).toBe("caution_high");
    expect(edgeCategory(edge({ severity: "moderate" }))).toBe("caution");
    expect(edgeCategory(edge({ type: "class_caution", severity: "high" }))).toBe("class");
    expect(edgeCategory(edge({ type: "duplicate_ingredient" }))).toBe("duplicate");
    expect(edgeCategory(edge({ kind: "structural", type: "CONTAINS" }))).toBe("contains");
    expect(
      edgeCategory(edge({ kind: "structural", type: "CONTRAINDICATED_WITH", level: "ban" })),
    ).toBe("ingredient_ban");
  });

  it("채팅 주소 읽기", () => {
    expect(parseGraphParams(new URLSearchParams("ids=1,2&names=a, b,"))).toEqual({
      ids: ["1", "2"],
      names: ["a", "b"],
    });
    expect(parseGraphParams(new URLSearchParams(""))).toEqual({ ids: [], names: [] });
  });
});
