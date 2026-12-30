import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HIGH, ds } from "./fixtures";
import { AUTO_NAVIGATE_DELAY_MS, ChatScreen } from "./ChatScreen";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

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

function route(diagnosis: () => Promise<Response> | Response) {
  fetchMock.mockImplementation(async (input, init) => {
    const path = String(input);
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
    expect(await screen.findByRole("status")).toHaveTextContent("답변을 만드는 중");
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
});
