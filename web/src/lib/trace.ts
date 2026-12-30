/**
 * 답변 동작 과정: 진행 이벤트(progress)와 Reasoning Trace(reasoning_trace.steps)를 화면용으로 바꾼다.
 * Trace는 시스템이 실제로 수행한 검색·판정·검증 단계 기록이다 (LLM 내부 추론이 아님).
 */
import type { ProgressEvent } from "@/lib/api";

export type TraceStep = {
  step_id: string;
  agent: string;
  status: string;
  summary?: string;
  duration_ms?: number;
  decision?: Record<string, unknown>;
  evidence?: unknown[];
  data_sources?: string[];
  warnings?: string[];
  order?: number;
};

export type ReasoningTrace = {
  pipeline_status?: string;
  duration_ms?: number;
  steps?: TraceStep[];
  disclaimer?: string;
};

/** 단계 이름 (step_id → 화면 표기). 모르는 단계는 agent 이름 */
export const STEP_LABELS: Record<string, string> = {
  query_agent: "질문 분석",
  query_analysis: "질문 분석",
  profile_context: "건강 프로필 확인",
  clarification_agent: "추가 확인 필요 여부",
  safety_agent: "안전성·응급 신호 확인",
  retrieval_agent: "의약품 검색",
  reranker: "근거 정렬",
  recommendation_agent: "추천 결정",
  validator: "답변 검증",
  generator: "답변 작성",
  navigation: "화면 이동 준비",
  pharmacy_search: "약국 검색",
  slot_extractor: "정보 추출",
};

export const stepLabel = (s: { step_id?: string | null; agent?: string | null }) =>
  (s.step_id && STEP_LABELS[s.step_id]) || s.agent || "처리 단계";

export const STATUS_LABEL: Record<string, string> = {
  success: "완료",
  warning: "주의",
  failed: "실패",
  skipped: "건너뜀",
};

export const DEFAULT_ACTIVITY = "답변을 준비하는 중";

/** 지금 하는 일 한 줄: 가장 최근 시작한 일(stage), 그 뒤 끝난 단계가 있으면 '…완료' */
export function activityLine(events: ProgressEvent[]): string {
  const last = events[events.length - 1];
  if (!last) return DEFAULT_ACTIVITY;
  if (last.type === "stage") return last.label || DEFAULT_ACTIVITY;
  return `${stepLabel(last)} 완료`;
}

export function asTrace(value: unknown): ReasoningTrace | null {
  if (!value || typeof value !== "object") return null;
  const trace = value as ReasoningTrace;
  return Array.isArray(trace.steps) ? trace : null;
}

/** 끝난 답변 요약: "6단계 · 3.2초" */
export function traceSummary(trace: ReasoningTrace | null, events: ProgressEvent[] = []): string {
  const steps = trace?.steps?.length ?? events.filter((e) => e.type === "step").length;
  const ms = trace?.duration_ms || events[events.length - 1]?.elapsed_ms || 0;
  const parts = [steps ? `${steps}단계` : null, ms ? `${(ms / 1000).toFixed(1)}초` : null];
  return parts.filter(Boolean).join(" · ");
}

export const seconds = (ms?: number | null) => `${((ms ?? 0) / 1000).toFixed(1)}초`;
