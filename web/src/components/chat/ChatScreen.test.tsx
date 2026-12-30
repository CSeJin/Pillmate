import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HIGH, ds } from "./fixtures";
import { AUTO_NAVIGATE_DELAY_MS, ChatScreen } from "./ChatScreen";

const push = vi.fn();
const replace = vi.fn();
let search = new URLSearchParams();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  useSearchParams: () => search,
}));

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const fetchMock = vi.fn<typeof fetch>();
const bodies = () =>
  fetchMock.mock.calls
    .filter(([path]) => path === "/api/diagnosis")
    .map(([, init]) => JSON.parse(String(init?.body)));

const answer = (extra: Record<string, unknown> = {}) =>
  json(200, {
    role: "ai",
    content: "**와파린과 이부프로펜…** (위험도: 높음)",
    message_id: "m2",
    user_message_id: "m1",
    data_version: "2026-10-22",
    data_sources: ds({ drug_check: HIGH }),
    ...extra,
  });

function route(
  diagnosis: () => Promise<Response> | Response,
  progress: (path: string) => Response = () => json(200, { known: false, done: false, events: [] }),
) {
  fetchMock.mockImplementation(async (input, init) => {
    const path = String(input);
    if (path.startsWith("/api/diagnosis/progress/")) return progress(path);
    if (path === "/api/chats" && init?.method === "POST")
      return json(201, { id: "c1", title: "t" });
    if (path.startsWith("/api/chats?") || path === "/api/chats")
      return json(200, { items: [], next_cursor: null });
    if (path === "/api/diagnosis") return diagnosis();
    return json(404, { detail: "없음" });
  });
}

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  push.mockReset();
  replace.mockReset();
  search = new URLSearchParams();
});
afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

async function send(text: string) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("메시지"), text);
  await user.click(screen.getByRole("button", { name: "보내기" }));
}

describe("채팅 화면", () => {
  it("첫 메시지에 상담을 만들고 판정 카드를 그린다", async () => {
    route(() => answer());
    render(<ChatScreen />);
    await send("70대인데 와파린 먹어요. 이부프로펜 먹어도 돼요?");
    expect(await screen.findByText("위험도 높음")).toBeVisible();
    const [body] = bodies();
    expect(body.chat_id).toBe("c1");
    expect(body.client_request_id).toMatch(/^[0-9a-f-]{36}$/);
    expect(body.confirm_profile).toBe(false);
    expect(replace).toHaveBeenCalledWith("/chat?id=c1", { scroll: false });
    expect(screen.getByText("70대인데 와파린 먹어요. 이부프로펜 먹어도 돼요?")).toBeVisible();
  });

  it("시간 초과 뒤 다시 시도는 같은 client_request_id로 보낸다", async () => {
    let n = 0;
    route(() => (n++ === 0 ? json(504, { detail: "시간 초과" }) : answer()));
    render(<ChatScreen />);
    await send("두통이 있어요");
    expect(await screen.findByRole("alert")).toHaveTextContent("시간 초과");
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    expect(await screen.findByText("위험도 높음")).toBeVisible();
    const [first, second] = bodies();
    expect(second.client_request_id).toBe(first.client_request_id);
  });

  it("건강설정 변경(409 profile_changed) → 기존 정보로 계속은 confirm_profile=true", async () => {
    let n = 0;
    route(() =>
      n++ === 0
        ? json(409, { detail: { code: "profile_changed", message: "건강설정이 변경되었습니다." } })
        : answer(),
    );
    render(<ChatScreen />);
    await send("두통이 있어요");
    await userEvent.click(await screen.findByRole("button", { name: "기존 상담 정보로 계속" }));
    await screen.findByText("위험도 높음");
    expect(bodies()[1].confirm_profile).toBe(true);
  });

  it("응답 대기 표시", async () => {
    let release: (r: Response) => void = () => {};
    route(() => new Promise<Response>((resolve) => (release = resolve)));
    render(<ChatScreen />);
    await send("두통");
    expect(await screen.findByRole("status")).toHaveTextContent("답변을 준비하는 중");
    expect(screen.getByRole("button", { name: "보내기" })).toBeDisabled();
    await act(async () => release(await answer()));
    await waitFor(() => expect(screen.queryByRole("status")).toBeNull());
  });

  it("그래프 요청 답변은 잠시 뒤 그래프 화면으로 이동", async () => {
    route(() =>
      answer({
        data_sources: ds({
          drug_check: HIGH,
          navigation: { target: "interaction_graph_page", drug_names: ["와파린", "이부프로펜"] },
        }),
        action: {
          kind: "interactions",
          view: "graph",
          auto_navigate: true,
          cited_products: HIGH.cited_products,
        },
      }),
    );
    render(<ChatScreen />);
    await send("와파린 이부프로펜 그래프로 보여줘");
    await screen.findByText("위험도 높음");
    expect(push).not.toHaveBeenCalled();
    await waitFor(
      () => expect(push).toHaveBeenCalledWith(expect.stringMatching(/^\/graph\?ids=/)),
      {
        timeout: AUTO_NAVIGATE_DELAY_MS + 1000,
      },
    );
  });

  it("진행 한 줄이 지금 하는 일을 보여 주고, 누르면 오른쪽 패널, 답변 뒤에는 Reasoning Trace", async () => {
    let release: (r: Response) => void = () => {};
    const events = [
      { type: "stage", stage: "start", label: "질문을 이해하는 중", seq: 1, elapsed_ms: 10 },
      {
        type: "step",
        step_id: "query_analysis",
        agent: "Query Agent",
        status: "success",
        summary: "약 이름 2개",
        duration_ms: 5,
        seq: 2,
        elapsed_ms: 40,
      },
      {
        type: "stage",
        stage: "interaction",
        label: "약물 상호작용·환자군 제한을 확인하는 중",
        seq: 3,
        elapsed_ms: 60,
      },
    ];
    route(
      () => new Promise<Response>((resolve) => (release = resolve)),
      (path) =>
        json(200, { known: true, done: false, events: path.endsWith("after=0") ? events : [] }),
    );
    render(<ChatScreen />);
    await send("와파린 먹는데 이부프로펜 먹어도 돼요?");
    const line = await screen.findByRole("status");
    await waitFor(() => expect(line).toHaveTextContent("약물 상호작용·환자군 제한을 확인하는 중"));
    await userEvent.click(within(line).getByRole("button"));
    const panel = screen.getByRole("complementary", { name: "동작 과정" });
    expect(panel).toHaveTextContent("질문 분석");
    expect(panel).toHaveTextContent("약 이름 2개");

    const trace = {
      duration_ms: 3200,
      disclaimer: "본 Trace는 시스템이 실제 수행한 검색·판정·검증 단계를 기록합니다.",
      steps: [
        {
          step_id: "safety_agent",
          agent: "Interaction / Safety",
          status: "warning",
          summary: "상호작용 1건 → 위험도 high",
          duration_ms: 120,
          decision: { risk_level: "high" },
        },
      ],
    };
    await act(async () => release(await answer({ reasoning_trace: trace, progress: events })));
    // 패널은 방금 답변의 과정으로 바뀐다
    const done = await screen.findByRole("region", { name: "Reasoning Trace" });
    expect(done).toHaveTextContent("안전성·응급 신호 확인");
    expect(done).toHaveTextContent("상호작용 1건 → 위험도 high");
    expect(done).toHaveTextContent("실제 수행한");
    const toggle = screen.getByRole("button", { name: /동작 과정 보기\s*· 1단계 · 3.2초/ });
    await userEvent.click(toggle);
    expect(screen.queryByRole("complementary", { name: "동작 과정" })).toBeNull();
    await userEvent.click(toggle);
    expect(screen.getByRole("complementary", { name: "동작 과정" })).toBeVisible();
  });

  it("주소의 id로 지난 상담을 불러온다 (메뉴바 상담 목록)", async () => {
    search = new URLSearchParams("id=c9");
    fetchMock.mockImplementation(async (input) =>
      String(input).startsWith("/api/chats/c9/messages")
        ? json(200, {
            items: [
              { id: "u1", role: "user", content: "두통이 있어요", sequence: 1 },
              { id: "a1", role: "assistant", content: "**안녕하세요**", metadata: {}, sequence: 2 },
            ],
            next_cursor: null,
          })
        : json(404, { detail: "없음" }),
    );
    render(<ChatScreen />);
    expect(await screen.findByText("두통이 있어요")).toBeVisible();
    expect(screen.getByText("안녕하세요")).toBeVisible();
  });
});
