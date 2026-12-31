import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

let search = new URLSearchParams();
vi.mock("next/navigation", () => ({ useSearchParams: () => search }));

import { PharmacyScreen } from "./PharmacyScreen";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const fetchMock = vi.fn<typeof fetch>();
const PLACE = {
  id: "p1",
  name: "건대입구역",
  address: "서울 광진구",
  latitude: 37.54,
  longitude: 127.07,
};
const SHOP = {
  id: "s1",
  name: "건대온누리약국",
  address: "서울 광진구 아차산로",
  latitude: 37.541,
  longitude: 127.071,
  phone: "02-123-4567",
  distance_m: 120,
  place_url: "https://place.map.kakao.com/s1",
};

function geolocation(result: "denied" | { lat: number; lng: number }) {
  const getCurrentPosition = vi.fn((ok: PositionCallback, fail: PositionErrorCallback) =>
    result === "denied"
      ? fail({ code: 1, PERMISSION_DENIED: 1 } as GeolocationPositionError)
      : ok({ coords: { latitude: result.lat, longitude: result.lng } } as GeolocationPosition),
  );
  Object.defineProperty(navigator, "geolocation", {
    value: { getCurrentPosition },
    configurable: true,
  });
  return getCurrentPosition;
}

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  fetchMock.mockImplementation(async (input) =>
    String(input).startsWith("/api/locations")
      ? json(200, { items: [PLACE] })
      : json(200, { items: [SHOP], has_next: false, page: 1 }),
  );
});
afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

describe("약국 조회 (#170)", () => {
  it("채팅에서 현재 위치로: 좌표로 약국 목록, 전화·길찾기·상세 링크", async () => {
    search = new URLSearchParams("mode=current_location&auto=1");
    geolocation({ lat: 37.5, lng: 127.0 });
    render(<PharmacyScreen />);
    expect(await screen.findByText("건대온누리약국")).toBeVisible();
    expect(fetchMock.mock.calls.map(([p]) => String(p))).toContain(
      "/api/pharmacies?lat=37.5&lng=127&radius=1000&page=1",
    );
    expect(screen.getByRole("link", { name: /02-123-4567/ })).toHaveAttribute(
      "href",
      "tel:021234567",
    );
    expect(screen.getByRole("link", { name: "길찾기" }).getAttribute("href")).toContain(
      "map.kakao.com/link/to/",
    );
    // 지도 키가 없는 환경: 목록만 + 안내
    expect(screen.getByText(/지도를 불러오지 못했습니다/)).toBeVisible();
  });

  it("위치 권한 거부: 안내 뒤 채팅이 준 장소 이름으로 검색", async () => {
    search = new URLSearchParams("mode=current_location&q=건대입구역&auto=1");
    geolocation("denied");
    render(<PharmacyScreen />);
    expect(await screen.findByText(/위치 권한이 거부되어/)).toBeVisible();
    expect(await screen.findByText("건대온누리약국")).toBeVisible();
    expect(screen.getByText(/건대입구역 기준/)).toBeVisible();
  });

  it("장소 이름으로 검색", async () => {
    search = new URLSearchParams();
    render(<PharmacyScreen />);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("동네·역·주소"), "건대입구역");
    await user.click(screen.getByRole("button", { name: "검색" }));
    await waitFor(() =>
      expect(fetchMock.mock.calls.map(([p]) => String(p))).toContain(
        `/api/locations?query=${encodeURIComponent("건대입구역")}`,
      ),
    );
    expect(await screen.findByText("건대온누리약국")).toBeVisible();
  });
});
