/**
 * 채팅 답변(ChatReply)을 카드로 그리기 위한 도우미.
 * 응답 종류는 data_sources의 키로 고른다 (docs/RESPONSE_SCHEMA.md). 문장은 서버 템플릿을 그대로 쓰고 여기서 만들지 않는다.
 */
import type { components } from "@/api/pillmate-api";

type S = components["schemas"];
export type DataSources = S["DataSources"];
export type DrugCheck = S["DrugCheck"];
export type Finding = S["Finding"];
export type Recommendation = S["Recommendation"];
export type Candidate = S["Candidate"];
export type Emergency = S["Emergency"];
export type ChatAction = S["ChatAction"];
export type CitedProduct = S["CitedProduct"];

/** 화면에 그릴 답변. 새 답변(POST /api/diagnosis)과 저장된 답변(GET messages의 metadata) 모두 이 모양으로 맞춘다 */
export type ReplyView = {
  content: string;
  data_sources?: DataSources | null;
  action?: ChatAction | null;
  data_version?: string | null;
  /** 동작 과정 (#168): Reasoning Trace와 진행 이벤트. 길면 서버가 trace를 빼고 details_omitted */
  reasoning_trace?: Record<string, unknown> | null;
  details_omitted?: boolean | null;
  progress?: S["ProgressEvent"][] | null;
};

/** 식약처 의약품안전나라 제품 상세 */
export const mfdsUrl = (itemSeq: string) =>
  `https://nedrug.mfds.go.kr/pbp/CCBBB01/getItemDetail?itemSeq=${encodeURIComponent(itemSeq)}`;

/** 카드로 그릴 구조화 필드가 있는지. 없으면 content(마크다운)만 보여 준다 */
export function hasCards(reply: ReplyView): boolean {
  const ds = reply.data_sources;
  return Boolean(ds?.emergency || ds?.drug_check || ds?.recommendation);
}

/** 판정 문장. 서버 verdict가 없으면(이전 형식 기록) content 첫 줄에서 강조·위험도 표기를 뗀다 */
export function verdictText(dc: DrugCheck, content: string): string {
  if (dc.verdict) return dc.verdict;
  const first = content.split("\n").find((line) => line.trim()) ?? "";
  return first
    .replace(/\*\*/g, "")
    .replace(/\s*\(위험도:[^)]*\)\s*$/, "")
    .trim();
}

/** 판단 근거 꼬리표. 답변(content)의 [병용금기]·[병용 주의·높음]·[병용 주의]와 같다 */
export function findingTag(f: Finding): string {
  if (f.level === "ban") return "병용금기";
  return f.severity === "high" ? "병용 주의·높음" : "병용 주의";
}

/** 근거 신뢰도 배지 (#144): 검수 완료·지지 문서 많음(reviewed·high)과 DUR(null)은 표시하지 않는다 */
export function needsReviewBadge(f: Finding): boolean {
  return f.confidence === "medium" || f.confidence === "low";
}

export const REVIEW_BADGE = "검수 전 자동 추출 근거";
export const CLASS_BADGE = "계열 경고";

/** 그래프 화면 주소 (#169가 ids·names를 읽는다). 출처 제품이 없으면 약 이름만 넘긴다 */
export function graphHref(products: CitedProduct[] = [], names: string[] = []): string | null {
  const ids = products.map((p) => p.item_seq).filter(Boolean);
  const params = new URLSearchParams();
  if (ids.length) params.set("ids", ids.join(","));
  if (names.length) params.set("names", names.join(","));
  if (!ids.length && names.length < 2) return null;
  return `/graph?${params.toString()}`;
}

/** 답변의 그래프 링크: 약 확인 출처 제품 → action.cited_products → navigation 약 이름 순 */
export function replyGraphHref(reply: ReplyView): string | null {
  const ds = reply.data_sources;
  const dc = ds?.drug_check;
  if (dc) return graphHref(dc.cited_products, dc.drug_names);
  if (reply.action?.kind === "interactions") {
    return graphHref(reply.action.cited_products, ds?.navigation?.drug_names ?? []);
  }
  if (ds?.navigation?.target === "interaction_graph_page") {
    return graphHref([], ds.navigation.drug_names);
  }
  return null;
}

/** 약국 화면 주소 (#170) */
export function pharmacyHref(action: ChatAction): string {
  const params = new URLSearchParams();
  if (action.search_mode) params.set("mode", action.search_mode);
  const query = action.fallback_query || action.query;
  if (query) params.set("q", query);
  if (action.auto_search) params.set("auto", "1");
  const qs = params.toString();
  return qs ? `/pharmacy?${qs}` : "/pharmacy";
}

/**
 * 새로 도착한 답변에서 바로 이동할 주소 (기록을 다시 불러올 때는 부르지 않는다).
 * - 그래프: 사용자가 그래프를 직접 요청했을 때(navigation.target = interaction_graph_page)만.
 *   상호작용 질문에도 서버가 auto_navigate를 주지만, 판정 카드를 읽게 버튼으로 둔다.
 * - 약국: 장소 없이 약국을 찾은 경우(navigation.target = pharmacy_page)만. 장소를 말한 경우는 답변에 목록이 있다.
 */
export function autoNavigateHref(reply: ReplyView): string | null {
  const action = reply.action;
  const target = reply.data_sources?.navigation?.target;
  if (!action?.auto_navigate) return null;
  if (action.kind === "interactions" && target === "interaction_graph_page") {
    return replyGraphHref(reply);
  }
  if (action.kind === "pharmacies" && target === "pharmacy_page") return pharmacyHref(action);
  return null;
}

export const RISK_CAUSE_LABEL: Record<Candidate["caution_causes"][number], string> = {
  current_drug: "드시는 약과 병용 주의",
  condition: "현재 상태 주의",
  allergy: "알레르기 관련 경고",
};

export const EMERGENCY_LEVEL_LABEL: Record<NonNullable<Emergency["level"]>, string> = {
  critical: "즉시 119",
  urgent: "응급실 방문",
  caution: "오늘 진료",
};
