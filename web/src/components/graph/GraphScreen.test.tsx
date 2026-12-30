import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { REVIEW_BADGE } from "@/lib/reply";
import type { GraphPayload } from "@/lib/graph";

let search = new URLSearchParams();
vi.mock("next/navigation", () => ({ useSearchParams: () => search }));
// 캔버스(Cytoscape)는 jsdom에서 그리지 않는다. 같은 내용은 상호작용 목록으로 확인한다
vi.mock("next/dynamic", () => ({
  default: () =>
    function FakeGraph({ edges }: { edges: unknown[] }) {
      return <div data-testid="graph">간선 {edges.length}</div>;
    },
}));

import { GraphScreen } from "./GraphScreen";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const fetchMock = vi.fn<typeof fetch>();

/** 데모: 와파린 + 이부프로펜 + 타이레놀 */
const PAYLOAD: GraphPayload = {
  ok: true,
  nodes: [
    {
      id: "drug:198700001",
      type: "Drug",
      label: "쿠파린정2밀리그램(와파린나트륨)",
      item_seq: "198700001",
      mapping_status: "RESOLVED",
    },
    {
      id: "drug:197700120",
      type: "Drug",
      label: "부루펜정200밀리그램(이부프로펜)",
      item_seq: "197700120",
      mapping_status: "RESOLVED",
    },
    {
      id: "drug:202106092",
      type: "Drug",
      label: "타이레놀정500밀리그람(아세트아미노펜)",
      item_seq: "202106092",
      mapping_status: "RESOLVED",
    },
    { id: "ingr:D1", type: "Ingredient", label: "와파린나트륨", code: "D1" },
  ],
  edges: [
    {
      id: "e1",
      source: "drug:198700001",
      target: "drug:197700120",
      kind: "interaction",
      type: "label_caution",
      level: "caution",
      severity: "high",
      confidence: "reviewed",
      message: "중증의 위장관계 출혈 위험이 높아질 수 있다.",
      evidence_source: "식약처 허가정보 사용상의 주의사항 — 통크린정",
    },
    {
      id: "e2",
      source: "drug:198700001",
      target: "drug:202106092",
      kind: "interaction",
      type: "class_caution",
      level: "caution",
      severity: "moderate",
      confidence: "low",
      drug_classes: ["항응고제"],
      message: "항응고 작용이 증가할 수 있다.",
      evidence_source: "식약처 허가정보 (계열 경고)",
    },
    { id: "e3", source: "drug:198700001", target: "ingr:D1", kind: "structural", type: "CONTAINS" },
  ],
  mapping: [
    {
      input: { kind: "item_seq", value: "198700001" },
      item_seq: "198700001",
      label: "쿠파린정2밀리그램(와파린나트륨)",
      mapping_status: "RESOLVED",
    },
    {
      input: { kind: "item_seq", value: "197700120" },
      item_seq: "197700120",
      label: "부루펜정200밀리그램(이부프로펜)",
      mapping_status: "RESOLVED",
    },
    {
      input: { kind: "item_seq", value: "202106092" },
      item_seq: "202106092",
      label: "타이레놀정500밀리그람(아세트아미노펜)",
      mapping_status: "RESOLVED",
    },
  ],
  warnings: [],
  errors: [],
  disclaimer: "상호작용 엣지가 없다고 복용 안전을 의미하지 않습니다.",
};

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  search = new URLSearchParams();
});
afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

const bodies = () =>
  fetchMock.mock.calls
    .filter(([p]) => p === "/api/drug-interaction-graph")
    .map(([, init]) => JSON.parse(String(init?.body)));

describe("상호작용 그래프 화면", () => {
  it("채팅에서 넘어온 ids로 바로 조회하고, 제품 이름·상호작용 목록·범례를 보인다", async () => {
    search = new URLSearchParams(
      "ids=198700001,197700120,202106092&names=와파린,이부프로펜,타이레놀",
    );
    fetchMock.mockResolvedValue(json(200, PAYLOAD));
    render(<GraphScreen />);
    expect(await screen.findByRole("region", { name: "상호작용 목록" })).toHaveTextContent(
      "상호작용 2건",
    );
    expect(bodies()[0]).toEqual({
      drug_ids: ["198700001", "197700120", "202106092"],
      drug_names: [],
      dur_only_subgraph: false,
      include_ingredient_nodes: false,
    });
    const chips = screen.getByRole("list", { name: "조회할 약" });
    expect(chips).toHaveTextContent("쿠파린정2밀리그램(와파린나트륨)");
    expect(screen.getByTestId("graph")).toHaveTextContent("간선 3");
    const legend = screen.getByRole("list", { name: "범례" });
    for (const name of ["병용금기", "병용 주의·높음", "계열 경고 (병용 주의)", "성분·효능 중복"]) {
      expect(legend).toHaveTextContent(name);
    }
  });

  it("간선을 고르면 근거·출처, 계열 경고, 검수 전 배지(low만)", async () => {
    search = new URLSearchParams("ids=198700001,197700120,202106092");
    fetchMock.mockResolvedValue(json(200, PAYLOAD));
    render(<GraphScreen />);
    const list = await screen.findByRole("region", { name: "상호작용 목록" });
    const [first, second] = within(list).getAllByRole("button");
    await userEvent.click(first);
    let detail = screen.getByRole("region", { name: "상호작용 근거" });
    expect(detail).toHaveTextContent("병용 주의·높음");
    expect(detail).toHaveTextContent("출처: 식약처 허가정보 사용상의 주의사항 — 통크린정");
    expect(within(detail).queryByText(REVIEW_BADGE)).toBeNull();
    await userEvent.click(second);
    detail = screen.getByRole("region", { name: "상호작용 근거" });
    expect(detail).toHaveTextContent("병용 주의 (계열 경고)");
    expect(detail).toHaveTextContent("계열: 항응고제");
    expect(within(detail).getByText(REVIEW_BADGE)).toBeVisible();
  });

  it("약 검색으로 추가하고 DUR 토글은 다시 조회", async () => {
    fetchMock.mockImplementation(async (input) =>
      String(input).startsWith("/api/medicines")
        ? json(200, {
            items: [
              { drug_id: "198700001", name_ko: "쿠파린정2밀리그램", ingredient: "와파린나트륨" },
            ],
          })
        : json(200, PAYLOAD),
    );
    render(<GraphScreen />);
    await userEvent.type(screen.getByLabelText("약 이름 검색"), "와파린");
    await userEvent.click(await screen.findByRole("option", { name: /쿠파린정2밀리그램/ }));
    expect(screen.getByRole("list", { name: "조회할 약" })).toHaveTextContent("쿠파린정2밀리그램");
    await userEvent.click(screen.getByRole("button", { name: "그래프 보기" }));
    await screen.findByRole("region", { name: "상호작용 목록" });
    await userEvent.click(screen.getByRole("checkbox", { name: "성분도 보기" }));
    await waitFor(() => expect(bodies()).toHaveLength(2));
    expect(bodies()[1].include_ingredient_nodes).toBe(true);
    await userEvent.click(screen.getByRole("checkbox", { name: /DUR 관련 성분만/ }));
    await waitFor(() => expect(bodies()).toHaveLength(3));
    expect(bodies()[2]).toMatchObject({ include_ingredient_nodes: true, dur_only_subgraph: true });
  });

  it("약 검색: 결과 없음·실패 안내", async () => {
    fetchMock.mockResolvedValueOnce(json(200, { items: [] }));
    render(<GraphScreen />);
    await userEvent.type(screen.getByLabelText("약 이름 검색"), "없는약");
    expect(await screen.findByText(/에 맞는 약을 찾지 못했습니다/)).toBeVisible();
    fetchMock.mockResolvedValueOnce(
      json(503, {
        detail: {
          code: "MEDICINE_DATABASE_UNAVAILABLE",
          message: "약품 정보 서버에 연결할 수 없습니다.",
        },
      }),
    );
    await userEvent.type(screen.getByLabelText("약 이름 검색"), "요");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "약품 정보 서버에 연결할 수 없습니다.",
    );
  });

  it("그래프 DB 연결 실패(503)와 상호작용 없음 안내", async () => {
    search = new URLSearchParams("names=와파린,아스피린");
    fetchMock.mockResolvedValueOnce(
      json(503, { detail: { ok: false, errors: ["Neo4j 연결 불가"] } }),
    );
    const { unmount } = render(<GraphScreen />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Graph DB");
    expect(bodies()[0].drug_names).toEqual(["와파린", "아스피린"]);
    unmount();
    fetchMock.mockResolvedValueOnce(json(200, { ...PAYLOAD, edges: [] }));
    render(<GraphScreen />);
    expect(await screen.findByRole("region", { name: "상호작용 목록" })).toHaveTextContent(
      "조회된 병용금기·병용 주의가 없습니다",
    );
  });
});
