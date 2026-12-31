"use client";

import { useEffect, useRef, useState } from "react";
import type { Pharmacy } from "@/lib/pharmacy";
import styles from "./PharmacyScreen.module.css";

// 카카오맵 JS SDK의 쓰는 부분만 (#170)
type LatLng = object;
type KakaoMaps = {
  load: (cb: () => void) => void;
  LatLng: new (lat: number, lng: number) => LatLng;
  LatLngBounds: new () => { extend: (p: LatLng) => void };
  Map: new (
    el: HTMLElement,
    opts: { center: LatLng; level: number },
  ) => {
    setBounds: (b: object) => void;
    setCenter: (p: LatLng) => void;
    panTo: (p: LatLng) => void;
    relayout: () => void;
  };
  Marker: new (opts: { position: LatLng; map?: object; title?: string; image?: object }) => {
    setMap: (m: object | null) => void;
  };
  CustomOverlay: new (opts: {
    position: LatLng;
    content: HTMLElement;
    yAnchor?: number;
    map?: object;
  }) => {
    setMap: (m: object | null) => void;
  };
  event: { addListener: (target: object, type: string, cb: () => void) => void };
};
declare global {
  interface Window {
    kakao?: { maps: KakaoMaps };
  }
}

const JS_KEY = process.env.NEXT_PUBLIC_KAKAO_JS_KEY ?? "";
let sdk: Promise<KakaoMaps> | null = null;

function loadSdk(): Promise<KakaoMaps> {
  if (sdk) return sdk;
  sdk = new Promise((resolve, reject) => {
    if (!JS_KEY) return reject(new Error("no key"));
    if (window.kakao?.maps) return window.kakao.maps.load(() => resolve(window.kakao!.maps));
    const script = document.createElement("script");
    script.src = `https://dapi.kakao.com/v2/maps/sdk.js?appkey=${JS_KEY}&autoload=false`;
    script.async = true;
    script.onload = () =>
      window.kakao?.maps
        ? window.kakao.maps.load(() => resolve(window.kakao!.maps))
        : reject(new Error("sdk"));
    script.onerror = () => reject(new Error("sdk"));
    document.head.appendChild(script);
  });
  sdk.catch(() => (sdk = null));
  return sdk;
}

export function KakaoMap({
  center,
  items,
  selected,
  onSelect,
}: {
  center: { lat: number; lng: number } | null;
  items: Pharmacy[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const state = useRef<{
    maps: KakaoMaps;
    map: InstanceType<KakaoMaps["Map"]>;
    layers: { setMap: (m: object | null) => void }[];
  } | null>(null);
  const [failed, setFailed] = useState(!JS_KEY);

  useEffect(() => {
    if (!center || !box.current || failed) return;
    let alive = true;
    loadSdk()
      .then((maps) => {
        if (!alive || !box.current) return;
        const pos = new maps.LatLng(center.lat, center.lng);
        if (!state.current)
          state.current = {
            maps,
            map: new maps.Map(box.current, { center: pos, level: 5 }),
            layers: [],
          };
        const { map } = state.current;
        state.current.layers.forEach((l) => l.setMap(null));
        const layers: { setMap: (m: object | null) => void }[] = [];
        const here = document.createElement("span");
        here.className = styles.here;
        here.setAttribute("aria-label", "검색 기준 위치");
        layers.push(new maps.CustomOverlay({ position: pos, content: here, map }));
        const bounds = new maps.LatLngBounds();
        bounds.extend(pos);
        for (const p of items) {
          const at = new maps.LatLng(p.latitude, p.longitude);
          const marker = new maps.Marker({ position: at, map, title: p.name });
          maps.event.addListener(marker, "click", () => onSelect(p.id));
          layers.push(marker);
          bounds.extend(at);
        }
        state.current.layers = layers;
        map.relayout();
        if (items.length) map.setBounds(bounds);
        else map.setCenter(pos);
      })
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [center, items, failed, onSelect]);

  useEffect(() => {
    const s = state.current;
    const p = items.find((x) => x.id === selected);
    if (s && p) s.map.panTo(new s.maps.LatLng(p.latitude, p.longitude));
  }, [selected, items]);

  if (failed)
    return (
      <p className={styles.mapFallback}>
        지도를 불러오지 못했습니다. 아래 목록과 &lsquo;카카오맵에서 보기&rsquo;를 이용해 주세요.
      </p>
    );
  return <div ref={box} className={styles.map} role="img" aria-label="주변 약국 지도" />;
}
