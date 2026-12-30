import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, DIAGNOSIS_TIMEOUT_MS, api, request, setCsrfToken } from "./api";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  setCsrfToken(null);
});
afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

async function errorOf(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (error) {
    expect(error).toBeInstanceOf(ApiError);
    return error as ApiError;
  }
  throw new Error("오류가 나야 한다");
}

describe("request", () => {
  it("쿠키를 붙이고 GET에는 CSRF 토큰을 보내지 않는다", async () => {
    setCsrfToken("t1");
    fetchMock.mockResolvedValue(json(200, { id: "u", email: "a@b.c", csrf_token: "t1" }));
    await api.me();
    const [path, init] = fetchMock.mock.calls[0];
    expect(path).toBe("/api/auth/me");
    expect(init?.credentials).toBe("include");
    expect((init?.headers as Record<string, string>)["x-csrf-token"]).toBeUndefined();
  });

  it("POST에는 CSRF 토큰과 JSON 본문을 보낸다", async () => {
    setCsrfToken("t1");
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await expect(api.logout()).resolves.toBeUndefined();
    const init = fetchMock.mock.calls[0][1];
    expect((init?.headers as Record<string, string>)["x-csrf-token"]).toBe("t1");
  });

  it.each([
    [401, "로그인이 필요합니다.", "unauthorized"],
    [403, "보안 토큰을 확인할 수 없습니다. 새로고침해주세요.", "forbidden"],
    [429, "요청이 너무 많습니다. 5분 후 다시 시도해주세요.", "rate_limited"],
    [422, [{ msg: "이메일 형식을 확인해주세요." }], "bad_request"],
  ])("%i → %s", async (status, detail, kind) => {
    fetchMock.mockResolvedValue(json(status, { detail }));
    const error = await errorOf(request("/api/x"));
    expect(error.kind).toBe(kind);
    expect(error.status).toBe(status);
    expect(error.message).toBe(Array.isArray(detail) ? detail[0].msg : detail);
  });

  it("서버 사용 중: 503과 409 busy·processing", async () => {
    fetchMock.mockResolvedValueOnce(
      json(503, { detail: { code: "failed", message: "상담 서버가 사용 중입니다." } }),
    );
    expect((await errorOf(request("/api/x"))).kind).toBe("busy");
    fetchMock.mockResolvedValueOnce(
      json(409, { detail: { code: "busy", message: "다른 요청이 처리 중입니다." } }),
    );
    const busy = await errorOf(request("/api/x"));
    expect([busy.kind, busy.code, busy.message]).toEqual([
      "busy",
      "busy",
      "다른 요청이 처리 중입니다.",
    ]);
    fetchMock.mockResolvedValueOnce(
      json(409, { detail: { code: "profile_changed", message: "변경됨" } }),
    );
    expect((await errorOf(request("/api/x"))).kind).toBe("conflict");
  });

  it("서버 시간 초과 504", async () => {
    fetchMock.mockResolvedValue(
      json(504, { detail: { code: "failed", message: "120초 안에 상담을 완료하지 못했습니다." } }),
    );
    expect((await errorOf(request("/api/x"))).kind).toBe("timeout");
  });

  it("JSON이 아닌 5xx는 백엔드 연결 실패(Next 프록시 ECONNREFUSED)", async () => {
    fetchMock.mockResolvedValue(new Response("Internal Server Error", { status: 500 }));
    const error = await errorOf(request("/api/auth/login"));
    expect([error.kind, error.message]).toEqual([
      "unreachable",
      "백엔드 서버에 연결할 수 없습니다. 백엔드가 켜져 있는지 확인해 주세요.",
    ]);
  });

  it("백엔드가 JSON으로 답한 500은 server", async () => {
    fetchMock.mockResolvedValue(
      json(500, {
        detail: {
          code: "server_error",
          message: "서버 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.",
        },
      }),
    );
    expect((await errorOf(request("/api/x"))).kind).toBe("server");
  });

  it("연결 실패는 network", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    expect((await errorOf(request("/api/x"))).kind).toBe("network");
  });

  it("클라이언트 시간 초과는 timeout", async () => {
    vi.useFakeTimers();
    fetchMock.mockImplementation(
      (_path, init) =>
        new Promise((_resolve, reject) =>
          init?.signal?.addEventListener("abort", () =>
            reject(new DOMException("aborted", "AbortError")),
          ),
        ),
    );
    const pending = errorOf(request("/api/x", { timeoutMs: 1000 }));
    await vi.advanceTimersByTimeAsync(1000);
    expect((await pending).kind).toBe("timeout");
  });

  it("상담 요청은 서버 한도(120초)보다 길게 기다린다", () => {
    expect(DIAGNOSIS_TIMEOUT_MS).toBeGreaterThan(120_000);
  });
});
