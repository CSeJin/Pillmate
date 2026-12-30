/**
 * 상호작용 그래프 (POST /api/drug-interaction-graph). 응답 모양은 agents/safety/interaction_graph.py.
 * OpenAPI에 응답 모델이 없어 여기서 타입을 정한다.
 */
import { request } from "@/lib/api";

export type GraphNode = {
  id: string;
  type: "Drug" | "Ingredient";
  label: string;
  item_seq?: string | null;
  code?: string | null;
  mapping_status?: string;
  graph_status?: string;
  highlight?: boolean;
};

export type EvidenceItem = {
  message: string;
  evidence_source?: string | null;
  source_url?: string | null;
};

export type GraphEdge = {
  id: string;
  source: string;
  target: string;
  kind: "interaction" | "structural";
  type: string;
  level?: "ban" | "caution" | null;
  verdict?: "BAN" | "CAUTION" | null;
  severity?: "high" | "moderate" | null;
  confidence?: "reviewed" | "high" | "medium" | "low" | null;
  drug_classes?: string[];
  effects?: string[];
  ingredient_pair?: string[] | null;
  message?: string;
  evidence_source?: string | null;
  source_url?: string | null;
  evidence_items?: EvidenceItem[];
};

export type GraphMapping = {
  input: { kind: string; value: string };
  item_seq?: string | null;
  label?: string | null;
  mapping_status: string;
};

export type GraphPayload = {
  ok: boolean;
  nodes: GraphNode[];
  edges: GraphEdge[];
  mapping: GraphMapping[];
  warnings: string[];
  errors: string[];
  disclaimer?: string;
};

export type GraphRequest = {
  drug_ids: string[];
  drug_names: string[];
  dur_only_subgraph: boolean;
  include_ingredient_nodes: boolean;
};

export type MedicineHit = {
  drug_id: string;
  name_ko: string;
  ingredient?: string;
  company?: string;
};

export const MAX_DRUGS = 10;

export const graphApi = {
  build: (body: GraphRequest) =>
    request<GraphPayload>("/api/drug-interaction-graph", {
      method: "POST",
      body,
      timeoutMs: 30_000,
    }),
  searchMedicines: (query: string, signal?: AbortSignal) =>
    request<{ items: MedicineHit[] }>(
      `/api/medicines?search=${encodeURIComponent(query)}&limit=10`,
      { signal },
    ),
};

/** 간선 종류 → 범례·스타일 키 */
export type EdgeCategory =
  "ban" | "caution_high" | "caution" | "class" | "duplicate" | "ingredient_ban" | "contains";

export function edgeCategory(e: GraphEdge): EdgeCategory {
  if (e.type === "CONTAINS") return "contains";
  if (e.type === "CONTRAINDICATED_WITH") return "ingredient_ban";
  if (e.type === "contraindication" || e.level === "ban") return "ban";
  if (e.type === "class_caution") return "class";
  if (e.type === "duplicate_ingredient" || e.type === "effect_duplicate") return "duplicate";
  return e.severity === "high" ? "caution_high" : "caution";
}

/** 범례 (색·선 모양). 스타일(CytoscapeGraph)과 같은 값을 쓴다 */
export const EDGE_STYLE: Record<
  EdgeCategory,
  { label: string; color: string; line: "solid" | "dashed" | "dotted"; width: number }
> = {
  ban: { label: "병용금기", color: "#b42318", line: "solid", width: 5 },
  caution_high: { label: "병용 주의·높음", color: "#d4561f", line: "solid", width: 4 },
  caution: { label: "병용 주의", color: "#e0a100", line: "solid", width: 3 },
  class: { label: "계열 경고 (병용 주의)", color: "#d4561f", line: "dashed", width: 3 },
  duplicate: { label: "성분·효능 중복", color: "#6b4fbb", line: "dotted", width: 3 },
  ingredient_ban: { label: "성분 간 병용금기", color: "#b42318", line: "solid", width: 2 },
  contains: { label: "제품 → 성분", color: "#9aa09a", line: "solid", width: 1 },
};

export const EDGE_TAG: Record<EdgeCategory, string> = {
  ban: "병용금기",
  caution_high: "병용 주의·높음",
  caution: "병용 주의",
  class: "병용 주의 (계열 경고)",
  duplicate: "성분·효능 중복",
  ingredient_ban: "성분 간 병용금기",
  contains: "포함 성분",
};

export const isInteraction = (e: GraphEdge) => e.kind === "interaction";

/** 채팅에서 넘어온 주소: /graph?ids=…&names=… */
export function parseGraphParams(params: URLSearchParams): { ids: string[]; names: string[] } {
  const split = (v: string | null) =>
    (v ?? "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  return { ids: split(params.get("ids")), names: split(params.get("names")) };
}

export const GRAPH_ERROR_MESSAGE =
  "약물 상호작용 데이터(Graph DB)에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요.";
export const EMPTY_INTERACTIONS =
  "고른 약들 사이에서 조회된 병용금기·병용 주의가 없습니다. 데이터에 모든 상호작용이 담긴 것은 아니므로 복용 전 약사와 상의하세요.";
