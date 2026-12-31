import { request } from "@/lib/api";

export type Place = {
  id: string;
  name: string;
  address: string;
  latitude: number;
  longitude: number;
};
export type Pharmacy = Place & { phone: string; distance_m: number; place_url: string };
export type PharmacyPage = { items: Pharmacy[]; has_next: boolean; page: number };
export const RADII = [500, 1000, 3000] as const;
export type Radius = (typeof RADII)[number];

export const pharmacyApi = {
  locations: (query: string) =>
    request<{ items: Place[] }>(`/api/locations?query=${encodeURIComponent(query)}`),
  nearby: (lat: number, lng: number, radius: Radius, page = 1) =>
    request<PharmacyPage>(`/api/pharmacies?lat=${lat}&lng=${lng}&radius=${radius}&page=${page}`),
};

/** 카카오맵 길찾기 (도착지만 지정, 출발지는 카카오맵이 현재 위치로) */
export function directionsUrl(p: Pharmacy): string {
  return `https://map.kakao.com/link/to/${encodeURIComponent(p.name)},${p.latitude},${p.longitude}`;
}

export function distanceText(m: number): string {
  return m < 1000 ? `${Math.round(m)}m` : `${(m / 1000).toFixed(1)}km`;
}

export type GeoResult =
  | { ok: true; lat: number; lng: number }
  | { ok: false; reason: "denied" | "unavailable" | "unsupported" };

/** 브라우저 현재 위치. 좌표는 서버에 저장하지 않는다(약국 검색 요청에만) */
export function currentPosition(timeoutMs = 10_000): Promise<GeoResult> {
  if (typeof navigator === "undefined" || !navigator.geolocation)
    return Promise.resolve({ ok: false, reason: "unsupported" });
  return new Promise((resolve) => {
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve({ ok: true, lat: pos.coords.latitude, lng: pos.coords.longitude }),
      (err) =>
        resolve({
          ok: false,
          reason: err.code === err.PERMISSION_DENIED ? "denied" : "unavailable",
        }),
      { enableHighAccuracy: false, timeout: timeoutMs, maximumAge: 60_000 },
    );
  });
}
