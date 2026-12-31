/**
 * 백엔드 API 클라이언트.
 * - 같은 출처 /api/* 로 부른다 (next.config.ts rewrites가 백엔드로 넘김). 로그인 쿠키는 브라우저가 붙인다.
 * - GET이 아닌 요청에는 로그인 때 받은 CSRF 토큰을 x-csrf-token으로 보낸다.
 * - 시간 초과·서버 사용 중·로그인 만료 등은 ApiError(kind)로 통일한다. 화면은 kind와 message만 본다.
 */
import type { components } from "@/api/pillmate-api";

export type ChatReply = components["schemas"]["ChatReply"];
export type ChatRequest = components["schemas"]["ChatRequest"];
/** 로그인한 회원. 카카오로만 가입한 계정은 email이 없고 display_name(카카오 닉네임)이 있다 (#182) */
export type Member = {
  id: string;
  email: string | null;
  display_name?: string | null;
  has_password?: boolean;
  providers?: string[];
  csrf_token: string;
};

export function memberLabel(member: Member): string {
  return member.email || member.display_name || "카카오 계정";
}
export type ProgressEvent = components["schemas"]["ProgressEvent"];
export type ProgressState = { known: boolean; done: boolean; events: ProgressEvent[] };

export type ApiErrorKind =
  | "unauthorized" // 401: 로그인 필요·만료
  | "forbidden" // 403: 허용되지 않은 출처, CSRF 불일치
  | "busy" // 503 또는 409 busy·processing: 서버(상담)가 사용 중
  | "timeout" // 504 또는 클라이언트 시간 초과
  | "conflict" // 그 밖의 409 (profile_changed, payload_conflict 등)
  | "rate_limited" // 429
  | "bad_request" // 400·404·422
  | "network" // 연결 실패
  | "unreachable" // 웹 서버가 백엔드에 닿지 못함 (프록시 실패: JSON이 아닌 5xx)
  | "server"; // 그 밖의 5xx

export const DEFAULT_MESSAGES: Record<ApiErrorKind, string> = {
  unauthorized: "로그인이 필요합니다.",
  forbidden: "요청을 처리할 수 없습니다. 새로고침 후 다시 시도해 주세요.",
  busy: "상담 서버가 사용 중입니다. 잠시 후 다시 시도해 주세요.",
  timeout: "응답 시간이 초과되었습니다. 다시 시도해 주세요.",
  conflict: "요청이 다른 변경과 충돌했습니다. 새로고침 후 다시 시도해 주세요.",
  rate_limited: "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.",
  bad_request: "입력 내용을 확인해 주세요.",
  network: "서버에 연결할 수 없습니다. 인터넷 연결을 확인해 주세요.",
  unreachable: "백엔드 서버에 연결할 수 없습니다. 백엔드가 켜져 있는지 확인해 주세요.",
  server: "서버 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.",
};

export class ApiError extends Error {
  constructor(
    public readonly kind: ApiErrorKind,
    public readonly status: number | null,
    message: string,
    public readonly code?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** 기본 시간 초과. 상담(POST /api/diagnosis)은 서버 한도 120초보다 조금 길게 */
export const DEFAULT_TIMEOUT_MS = 15_000;
export const DIAGNOSIS_TIMEOUT_MS = 130_000;

let csrfToken: string | null = null;
export const setCsrfToken = (token: string | null) => {
  csrfToken = token;
};
export const getCsrfToken = () => csrfToken;

type Detail = string | { code?: string; message?: string } | { msg?: string }[] | undefined;

function parseDetail(detail: Detail): { message?: string; code?: string } {
  if (typeof detail === "string") return { message: detail };
  if (Array.isArray(detail)) return { message: detail[0]?.msg };
  if (detail && typeof detail === "object") return { message: detail.message, code: detail.code };
  return {};
}

export function errorKind(status: number, code?: string): ApiErrorKind {
  if (status === 401) return "unauthorized";
  if (status === 403) return "forbidden";
  if (status === 429) return "rate_limited";
  if (status === 503) return "busy";
  if (status === 504) return "timeout";
  if (status === 409) return code === "busy" || code === "processing" ? "busy" : "conflict";
  if (status >= 500) return "server";
  return "bad_request";
}

export type RequestOptions = {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  timeoutMs?: number;
  signal?: AbortSignal;
};

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, timeoutMs = DEFAULT_TIMEOUT_MS, signal } = options;
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const onAbort = () => controller.abort();
  signal?.addEventListener("abort", onAbort, { once: true });

  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrfToken) headers["x-csrf-token"] = csrfToken;

  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "include",
      signal: controller.signal,
    });
  } catch (error) {
    if (timedOut) throw new ApiError("timeout", null, DEFAULT_MESSAGES.timeout);
    if (signal?.aborted) throw error; // 호출한 쪽이 취소함
    throw new ApiError("network", null, DEFAULT_MESSAGES.network);
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", onAbort);
  }

  if (response.ok) {
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }
  let detail: Detail;
  try {
    detail = ((await response.json()) as { detail?: Detail }).detail;
  } catch {
    // 백엔드는 처리 못 한 오류도 JSON으로 답한다. JSON이 아닌 5xx는 Next 프록시가 백엔드에 닿지 못한 것
    if (response.status >= 500) {
      throw new ApiError("unreachable", response.status, DEFAULT_MESSAGES.unreachable);
    }
    detail = undefined;
  }
  const { message, code } = parseDetail(detail);
  const kind = errorKind(response.status, code);
  throw new ApiError(kind, response.status, message || DEFAULT_MESSAGES[kind], code);
}

export const api = {
  me: () => request<Member>("/api/auth/me"),
  login: (email: string, password: string) =>
    request<Member>("/api/auth/login", { method: "POST", body: { email, password } }),
  logout: () => request<void>("/api/auth/logout", { method: "POST" }),
  diagnosis: (body: ChatRequest, signal?: AbortSignal) =>
    request<ChatReply>("/api/diagnosis", {
      method: "POST",
      body,
      timeoutMs: DIAGNOSIS_TIMEOUT_MS,
      signal,
    }),
  /** 답변을 만드는 동안의 진행 이벤트 (after 이후만) */
  progress: (clientRequestId: string, after = 0, signal?: AbortSignal) =>
    request<ProgressState>(
      `/api/diagnosis/progress/${encodeURIComponent(clientRequestId)}?after=${after}`,
      { timeoutMs: 5_000, signal },
    ),
};
