import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Profile } from "@/lib/profile";

const replace = vi.fn();
let search = new URLSearchParams();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => search,
}));
const logout = vi.fn().mockResolvedValue(undefined);
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ logout }) }));

import { ProfileScreen } from "./ProfileScreen";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const fetchMock = vi.fn<typeof fetch>();

const EMPTY: Profile = {
  gender: "unspecified",
  age: null,
  allergy_status: "unknown",
  medication_status: "unknown",
  pregnancy_status: "unknown",
  condition_status: "unknown",
  allergies: [],
  medications: [],
  conditions: [],
  version: 3,
};

const puts = () =>
  fetchMock.mock.calls
    .filter(([p, init]) => p === "/api/users/me/profile" && init?.method === "PUT")
    .map(([, init]) => JSON.parse(String(init?.body)));

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  search = new URLSearchParams();
});
afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

function route(
  profile: Profile = EMPTY,
  save: (body: unknown) => Response = (b) => json(200, { ...(b as object), version: 4 }),
) {
  fetchMock.mockImplementation(async (input, init) => {
    const path = String(input);
    if (path === "/api/users/me/profile" && init?.method === "PUT")
      return save(JSON.parse(String(init.body)));
    if (path === "/api/users/me/profile") return json(200, profile);
    if (path.startsWith("/api/users/me/medications/search"))
      return json(200, {
        items: [{ drug_id: "200502107", name: "쿠파린정5밀리그램(와파린나트륨)" }],
      });
    return json(404, { detail: "없음" });
  });
}

describe("건강 프로필", () => {
  it("데모: 72세 + 와파린 + 간 질환·임신 아님을 저장", async () => {
    route();
    render(<ProfileScreen />);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("나이 (만)"), "72");
    await user.selectOptions(screen.getByLabelText("성별"), "female");
    await user.click(
      within(screen.getByRole("radiogroup", { name: "임신 여부" })).getByLabelText("아니요"),
    );
    await user.click(screen.getByRole("button", { name: "간 질환" }));
    await user.type(screen.getByLabelText("복용약 검색"), "쿠파린");
    await user.click(await screen.findByRole("option", { name: /쿠파린정5밀리그램/ }));
    await user.click(
      within(screen.getByRole("radiogroup", { name: "알레르기 여부" })).getByLabelText("없음"),
    );
    await user.click(screen.getByRole("button", { name: "저장" }));
    expect(await screen.findByRole("status")).toHaveTextContent("저장했습니다");
    expect(puts()[0]).toEqual({
      gender: "female",
      age: 72,
      allergy_status: "none",
      medication_status: "known",
      condition_status: "known",
      pregnancy_status: "no",
      allergies: [],
      medications: [{ drug_id: "200502107", name: "쿠파린정5밀리그램(와파린나트륨)" }],
      conditions: ["간 질환"],
      version: 3,
    });
  });

  it("남성이면 임신 여부를 숨기고 보내지 않는다, 직접 입력한 기저질환은 태그로", async () => {
    route({ ...EMPTY, pregnancy_status: "yes", gender: "female" });
    render(<ProfileScreen />);
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("성별"), "male");
    expect(screen.queryByRole("radiogroup", { name: "임신 여부" })).toBeNull();
    await user.type(screen.getByLabelText("기저질환 직접 입력"), "녹내장{enter}");
    expect(screen.getByRole("list", { name: "입력한 기저질환" })).toHaveTextContent("녹내장");
    await user.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(puts()).toHaveLength(1));
    expect(puts()[0]).toMatchObject({
      gender: "male",
      pregnancy_status: "unknown",
      conditions: ["녹내장"],
      condition_status: "known",
    });
  });

  it("'없음'을 고르면 목록을 비운다, 다른 화면에서 바뀌면(409) 다시 불러오기", async () => {
    route({ ...EMPTY, allergy_status: "known", allergies: ["아스피린"] }, () =>
      json(409, {
        detail: "다른 화면에서 설정이 변경되었습니다. 최신 설정을 불러와 다시 편집해주세요.",
      }),
    );
    render(<ProfileScreen />);
    const user = userEvent.setup();
    expect(await screen.findByRole("list", { name: "알레르기 목록" })).toHaveTextContent(
      "아스피린",
    );
    await user.click(
      within(screen.getByRole("radiogroup", { name: "알레르기 여부" })).getByLabelText("없음"),
    );
    expect(screen.queryByRole("list", { name: "알레르기 목록" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "저장" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "다른 화면에서 설정이 변경되었습니다",
    );
    await user.click(screen.getByRole("button", { name: "최신 설정 불러오기" }));
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.filter(
          ([p, i]) => p === "/api/users/me/profile" && i?.method === "GET",
        ),
      ).toHaveLength(2),
    );
  });

  it("가입 직후 환영 문구", async () => {
    search = new URLSearchParams("welcome=1");
    route();
    render(<ProfileScreen />);
    expect(await screen.findByText(/가입을 환영합니다/)).toBeVisible();
  });
});
