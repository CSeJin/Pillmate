"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, DEFAULT_MESSAGES } from "@/lib/api";
import {
  RADII,
  currentPosition,
  directionsUrl,
  distanceText,
  pharmacyApi,
  type Pharmacy,
  type Place,
  type Radius,
} from "@/lib/pharmacy";
import { KakaoMap } from "./KakaoMap";
import styles from "./PharmacyScreen.module.css";

type Anchor = { lat: number; lng: number; label: string };

const DENIED = "위치 권한이 거부되어 현재 위치로 찾을 수 없습니다. 동네·역 이름으로 검색해 주세요.";
const UNAVAILABLE = "현재 위치를 확인하지 못했습니다. 동네·역 이름으로 검색해 주세요.";

function errorText(e: unknown) {
  return e instanceof ApiError ? e.message : DEFAULT_MESSAGES.server;
}

/** 약국 조회 (#170): 현재 위치 또는 장소 이름 → 주변 약국 목록 + 지도.
 *  채팅에서 오면 ?mode=current_location|query&q=…&auto=1 (lib/reply pharmacyHref) */
export function PharmacyScreen() {
  const params = useSearchParams();
  const mode = params.get("mode");
  const initialQuery = params.get("q") ?? "";
  const auto = params.get("auto") === "1";

  const [query, setQuery] = useState(initialQuery);
  const [radius, setRadius] = useState<Radius>(1000);
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const [places, setPlaces] = useState<Place[]>([]);
  const [items, setItems] = useState<Pharmacy[]>([]);
  const [page, setPage] = useState(1);
  const [hasNext, setHasNext] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);

  const loadNearby = useCallback(async (a: Anchor, r: Radius, p = 1) => {
    setBusy(true);
    setError(null);
    try {
      const res = await pharmacyApi.nearby(a.lat, a.lng, r, p);
      setItems((cur) => (p === 1 ? res.items : [...cur, ...res.items]));
      setPage(res.page);
      setHasNext(res.has_next);
      if (p === 1) setSelected(null);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }, []);

  const searchPlace = useCallback(
    // keepNotice: 위치 권한 거부 안내를 남긴 채 장소 이름으로 이어서 검색할 때
    async (q: string, keepNotice = false) => {
      const text = q.trim();
      if (!text) return;
      setBusy(true);
      setError(null);
      if (!keepNotice) setNotice(null);
      try {
        const res = await pharmacyApi.locations(text);
        setPlaces(res.items);
        const first = res.items[0];
        if (!first) {
          setBusy(false);
          setItems([]);
          setAnchor(null);
          setError(`'${text}'에 해당하는 장소를 찾지 못했습니다. 다른 이름으로 검색해 주세요.`);
          return;
        }
        const a = { lat: first.latitude, lng: first.longitude, label: first.name };
        setAnchor(a);
        await loadNearby(a, radius);
      } catch (e) {
        setBusy(false);
        setError(errorText(e));
      }
    },
    [loadNearby, radius],
  );

  const searchHere = useCallback(async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    const pos = await currentPosition();
    if (!pos.ok) {
      setBusy(false);
      setNotice(pos.reason === "denied" ? DENIED : UNAVAILABLE);
      // 위치 권한 거부 경로: 채팅이 준 장소 이름(fallback_query)이 있으면 그것으로
      if (initialQuery) await searchPlace(initialQuery, true);
      return;
    }
    setPlaces([]);
    const a = { lat: pos.lat, lng: pos.lng, label: "현재 위치" };
    setAnchor(a);
    await loadNearby(a, radius);
  }, [initialQuery, loadNearby, radius, searchPlace]);

  // 채팅에서 온 경우 한 번만 자동 검색. 효과 안에서 바로 setState하지 않게 다음 틱으로 미룬다
  useEffect(() => {
    if (!auto) return;
    const timer = setTimeout(() => {
      if (started.current) return;
      started.current = true;
      if (mode === "query" && initialQuery) void searchPlace(initialQuery);
      else void searchHere();
    }, 0);
    return () => clearTimeout(timer);
  }, [auto, mode, initialQuery, searchPlace, searchHere]);

  function changeRadius(r: Radius) {
    setRadius(r);
    if (anchor) void loadNearby(anchor, r);
  }

  function pickPlace(id: string) {
    const p = places.find((x) => x.id === id);
    if (!p) return;
    const a = { lat: p.latitude, lng: p.longitude, label: p.name };
    setAnchor(a);
    void loadNearby(a, radius);
  }

  const center = useMemo(() => (anchor ? { lat: anchor.lat, lng: anchor.lng } : null), [anchor]);

  return (
    <section className={styles.page} aria-label="약국 조회">
      <h1 className={styles.title}>약국 조회</h1>

      <form
        className={styles.search}
        onSubmit={(e) => {
          e.preventDefault();
          void searchPlace(query);
        }}
      >
        <input
          aria-label="동네·역·주소"
          placeholder="동네·역·주소 (예: 건대입구역)"
          value={query}
          maxLength={100}
          onChange={(e) => setQuery(e.target.value)}
        />
        <button type="submit" disabled={busy || !query.trim()}>
          검색
        </button>
      </form>
      <div className={styles.controls}>
        <button
          type="button"
          className={styles.hereButton}
          onClick={() => void searchHere()}
          disabled={busy}
        >
          📍 현재 위치로 찾기
        </button>
        <label>
          반경
          <select value={radius} onChange={(e) => changeRadius(Number(e.target.value) as Radius)}>
            {RADII.map((r) => (
              <option key={r} value={r}>
                {distanceText(r)}
              </option>
            ))}
          </select>
        </label>
        {places.length > 1 && anchor && (
          <label>
            기준 장소
            <select
              value={places.find((p) => p.name === anchor.label)?.id ?? ""}
              onChange={(e) => pickPlace(e.target.value)}
            >
              {places.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {notice && (
        <p role="status" className={styles.notice}>
          {notice}
        </p>
      )}
      {error && (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      )}

      {anchor && (
        <KakaoMap center={center} items={items} selected={selected} onSelect={setSelected} />
      )}

      {anchor && (
        <p className={styles.summary} aria-live="polite">
          {busy
            ? "약국을 찾는 중…"
            : `${anchor.label} 기준 ${distanceText(radius)} 안 약국 ${items.length}곳${hasNext ? " 이상" : ""}`}
        </p>
      )}
      {!anchor && !busy && !error && !notice && (
        <p className={styles.muted}>현재 위치로 찾거나 동네·역 이름으로 검색해 주세요.</p>
      )}

      <ol className={styles.list}>
        {items.map((p) => (
          <li
            key={p.id}
            className={p.id === selected ? `${styles.item} ${styles.active}` : styles.item}
          >
            <button type="button" className={styles.itemHead} onClick={() => setSelected(p.id)}>
              <strong>{p.name}</strong>
              <span className={styles.distance}>{distanceText(p.distance_m)}</span>
            </button>
            <p className={styles.address}>{p.address}</p>
            <p className={styles.links}>
              {p.phone && <a href={`tel:${p.phone.replace(/[^0-9+]/g, "")}`}>📞 {p.phone}</a>}
              <a href={p.place_url} target="_blank" rel="noreferrer">
                영업시간·상세 (카카오맵)
              </a>
              <a href={directionsUrl(p)} target="_blank" rel="noreferrer">
                길찾기
              </a>
            </p>
          </li>
        ))}
      </ol>
      {hasNext && anchor && (
        <button
          type="button"
          className={styles.more}
          disabled={busy}
          onClick={() => void loadNearby(anchor, radius, page + 1)}
        >
          더 보기
        </button>
      )}
      <p className={styles.muted}>
        영업시간은 카카오맵 정보이며 바뀔 수 있습니다. 방문 전에 전화로 확인해 주세요. 위치 정보는
        검색에만 쓰고 저장하지 않습니다.
      </p>
    </section>
  );
}
