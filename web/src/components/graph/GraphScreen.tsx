"use client";

import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import {
  EDGE_STYLE,
  EDGE_TAG,
  EMPTY_INTERACTIONS,
  GRAPH_ERROR_MESSAGE,
  MAX_DRUGS,
  edgeCategory,
  graphApi,
  isInteraction,
  parseGraphParams,
  type EdgeCategory,
  type GraphEdge,
  type GraphPayload,
  type MedicineHit,
} from "@/lib/graph";
import { REVIEW_BADGE, mfdsUrl } from "@/lib/reply";
import styles from "./GraphScreen.module.css";

// 캔버스는 브라우저에서만 (서버 렌더·테스트에서 불러오지 않는다)
const CytoscapeGraph = dynamic(() => import("./CytoscapeGraph").then((m) => m.CytoscapeGraph), {
  ssr: false,
  loading: () => <p className={styles.muted}>그래프를 불러오는 중…</p>,
});

type Pick = { key: string; item_seq?: string; name: string };

const LEGEND: EdgeCategory[] = ["ban", "caution_high", "caution", "class", "duplicate"];

function initialPicks(ids: string[], names: string[]): Pick[] {
  if (ids.length) return ids.map((id) => ({ key: `id:${id}`, item_seq: id, name: id }));
  return names.map((n) => ({ key: `name:${n}`, name: n }));
}

function LegendLine({ category }: { category: EdgeCategory }) {
  const s = EDGE_STYLE[category];
  return (
    <svg width="36" height="10" aria-hidden="true">
      <line
        x1="2"
        y1="5"
        x2="34"
        y2="5"
        stroke={s.color}
        strokeWidth={Math.max(2, s.width - 1)}
        strokeDasharray={s.line === "dashed" ? "6 4" : s.line === "dotted" ? "2 3" : undefined}
      />
    </svg>
  );
}

export function GraphScreen() {
  const params = useSearchParams();
  const fromChat = useMemo(() => parseGraphParams(params), [params]);
  const [initial] = useState<Pick[]>(() => initialPicks(fromChat.ids, fromChat.names));
  const [picks, setPicks] = useState<Pick[]>(initial);
  const [durOnly, setDurOnly] = useState(false);
  const [showIngredients, setShowIngredients] = useState(false);
  const [result, setResult] = useState<GraphPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState<{
    q: string;
    status: "loading" | "done" | "error";
    items: MedicineHit[];
    message?: string;
  } | null>(null);
  const autoRun = useRef(initial.length > 0);

  const run = useCallback(async (list: Pick[], dur: boolean, ingredients: boolean) => {
    if (list.length === 0) return;
    setLoading(true);
    setError(null);
    setSelected(null);
    try {
      const payload = await graphApi.build({
        drug_ids: list.filter((p) => p.item_seq).map((p) => p.item_seq!),
        drug_names: list.filter((p) => !p.item_seq).map((p) => p.name),
        dur_only_subgraph: dur,
        include_ingredient_nodes: ingredients,
      });
      setResult(payload);
      // 제품 이름으로 칩 이름을 바꾼다 (채팅에서 품목코드만 넘어온 경우)
      const labels = new Map(payload.mapping.map((m) => [m.input.value, m.label || m.input.value]));
      setPicks((cur) =>
        cur.map((p) => ({ ...p, name: labels.get(p.item_seq ?? p.name) ?? p.name })),
      );
    } catch (e) {
      setResult(null);
      setError(
        e instanceof ApiError && e.status === 503
          ? GRAPH_ERROR_MESSAGE
          : e instanceof Error
            ? e.message
            : GRAPH_ERROR_MESSAGE,
      );
    } finally {
      setLoading(false);
    }
  }, []);

  // 채팅에서 넘어오면 바로 조회 (화면에서 약을 고를 때는 "그래프 보기"를 누른다)
  useEffect(() => {
    if (!autoRun.current) return;
    autoRun.current = false;
    void run(initial, false, false);
  }, [initial, run]);

  // 약 검색 (입력 300ms 뒤)
  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      setSearch({ q, status: "loading", items: [] });
      graphApi
        .searchMedicines(q, controller.signal)
        .then((res) => setSearch({ q, status: "done", items: res.items }))
        .catch((e: unknown) => {
          if (controller.signal.aborted) return;
          setSearch({
            q,
            status: "error",
            items: [],
            message: e instanceof Error ? e.message : "약 검색에 실패했습니다.",
          });
        });
    }, 300);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query]);

  function add(hit: MedicineHit) {
    if (picks.length >= MAX_DRUGS || picks.some((p) => p.item_seq === hit.drug_id)) return;
    setPicks((cur) => [
      ...cur,
      { key: `id:${hit.drug_id}`, item_seq: hit.drug_id, name: hit.name_ko },
    ]);
    setQuery("");
    setSearch(null);
  }

  function remove(key: string) {
    setPicks((cur) => cur.filter((p) => p.key !== key));
  }

  function toggleDur(next: boolean) {
    setDurOnly(next);
    if (result) void run(picks, next, showIngredients);
  }

  function toggleIngredients(next: boolean) {
    setShowIngredients(next);
    if (result) void run(picks, durOnly, next);
  }

  const q = query.trim();
  const current = q.length >= 2 && search?.q === q ? search : null;
  const searching = q.length >= 2 && (!current || current.status === "loading");
  const added = new Set(picks.map((p) => p.item_seq).filter(Boolean));
  const nodes = result?.nodes ?? [];
  const edges = result?.edges ?? [];
  const label = (id: string) => nodes.find((n) => n.id === id)?.label ?? id;
  const interactions = edges.filter(isInteraction);
  const chosen = edges.find((e) => e.id === selected) ?? null;
  const unmapped = (result?.mapping ?? []).filter((m) => m.mapping_status !== "RESOLVED");

  return (
    <section className={styles.page} aria-label="상호작용 그래프 조회">
      <h1 className={styles.title}>상호작용 그래프 조회</h1>

      <div className={styles.controls}>
        <ul className={styles.picks} aria-label="조회할 약">
          {picks.map((p) => (
            <li key={p.key} className={styles.chip}>
              <span title={p.name}>{p.name}</span>
              <button type="button" aria-label={`${p.name} 빼기`} onClick={() => remove(p.key)}>
                ×
              </button>
            </li>
          ))}
        </ul>
        <div className={styles.search}>
          <label htmlFor="drug-search" className={styles.srOnly}>
            약 이름 검색
          </label>
          <input
            id="drug-search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={
              picks.length >= MAX_DRUGS ? `최대 ${MAX_DRUGS}개까지` : "약 이름·성분으로 검색해 추가"
            }
            disabled={picks.length >= MAX_DRUGS}
            autoComplete="off"
          />
          {q.length >= 2 && (
            <div className={styles.hits} role="listbox" aria-label="검색 결과">
              {searching ? (
                <p className={styles.hitNote}>검색 중…</p>
              ) : current?.status === "error" ? (
                <p className={styles.hitNote} role="alert">
                  {current.message}
                </p>
              ) : current && current.items.length === 0 ? (
                <p className={styles.hitNote}>&lsquo;{q}&rsquo;에 맞는 약을 찾지 못했습니다.</p>
              ) : (
                current?.items.map((h) => (
                  <button
                    key={h.drug_id}
                    type="button"
                    role="option"
                    aria-selected={false}
                    disabled={added.has(h.drug_id)}
                    onClick={() => add(h)}
                  >
                    {h.name_ko}
                    {added.has(h.drug_id) ? (
                      <span className={styles.muted}> 추가됨</span>
                    ) : (
                      h.ingredient && <span className={styles.muted}> {h.ingredient}</span>
                    )}
                  </button>
                ))
              )}
            </div>
          )}
        </div>
        <div className={styles.row}>
          <button
            type="button"
            className={styles.primary}
            onClick={() => void run(picks, durOnly, showIngredients)}
            disabled={loading || picks.length === 0}
          >
            {loading ? "조회 중…" : "그래프 보기"}
          </button>
          <label className={styles.toggle}>
            <input
              type="checkbox"
              checked={showIngredients}
              onChange={(e) => toggleIngredients(e.target.checked)}
            />
            성분도 보기
          </label>
          {showIngredients && (
            <label className={styles.toggle}>
              <input
                type="checkbox"
                checked={durOnly}
                onChange={(e) => toggleDur(e.target.checked)}
              />
              DUR 관련 성분만 (복합제 성분이 많을 때)
            </label>
          )}
        </div>
      </div>

      {error && (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      )}

      {result && (
        <>
          {unmapped.length > 0 && (
            <ul className={styles.notice} aria-label="찾지 못한 약">
              {unmapped.map((m) => (
                <li key={m.input.value}>
                  &lsquo;{m.label || m.input.value}&rsquo;:{" "}
                  {m.mapping_status === "AMBIGUOUS"
                    ? "여러 제품에 해당합니다. 검색해서 제품을 골라 주세요."
                    : "제품을 찾지 못해 상호작용을 확인하지 못했습니다."}
                </li>
              ))}
            </ul>
          )}

          <div className={styles.canvas}>
            <CytoscapeGraph
              nodes={nodes}
              edges={edges}
              selectedId={selected}
              onSelectEdge={setSelected}
            />
          </div>

          <ul className={styles.legend} aria-label="범례">
            {LEGEND.map((c) => (
              <li key={c}>
                <LegendLine category={c} /> {EDGE_STYLE[c].label}
              </li>
            ))}
            <li>
              <span className={styles.dotDrug} aria-hidden="true" /> 제품
            </li>
            <li>
              <span className={styles.dotIngr} aria-hidden="true" /> 성분
            </li>
          </ul>

          <section aria-label="상호작용 목록">
            <h2 className={styles.subTitle}>상호작용 {interactions.length}건</h2>
            {interactions.length === 0 ? (
              <p className={styles.muted}>{EMPTY_INTERACTIONS}</p>
            ) : (
              <ul className={styles.edges}>
                {interactions.map((e) => (
                  <li key={e.id}>
                    <button
                      type="button"
                      aria-pressed={selected === e.id}
                      className={
                        selected === e.id ? `${styles.edge} ${styles.edgeOn}` : styles.edge
                      }
                      onClick={() => setSelected(selected === e.id ? null : e.id)}
                    >
                      <EdgeTag edge={e} /> {label(e.source)} ↔ {label(e.target)}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {chosen && <EdgeDetail edge={chosen} label={label} />}

          {result.disclaimer && <p className={styles.muted}>{result.disclaimer}</p>}
        </>
      )}
    </section>
  );
}

function EdgeTag({ edge }: { edge: GraphEdge }) {
  const c = edgeCategory(edge);
  return (
    <span
      className={styles.tag}
      style={{ borderColor: EDGE_STYLE[c].color, color: EDGE_STYLE[c].color }}
    >
      {EDGE_TAG[c]}
    </span>
  );
}

function EdgeDetail({ edge, label }: { edge: GraphEdge; label: (id: string) => string }) {
  const extra = (edge.evidence_items ?? []).slice(1);
  const review = edge.confidence === "medium" || edge.confidence === "low";
  const productSeq = (id: string) => /^drug:(\d{9})$/.exec(id)?.[1] ?? null;
  return (
    <section className={styles.detail} aria-label="상호작용 근거">
      <h2 className={styles.subTitle}>
        {label(edge.source)} ↔ {label(edge.target)}
      </h2>
      <p className={styles.tags}>
        <EdgeTag edge={edge} />
        {review && <span className={styles.review}>{REVIEW_BADGE}</span>}
        {edge.drug_classes?.length ? (
          <span className={styles.muted}>계열: {edge.drug_classes.join(", ")}</span>
        ) : null}
      </p>
      {edge.message && <p>{edge.message}</p>}
      {edge.evidence_source && <p className={styles.muted}>출처: {edge.evidence_source}</p>}
      {extra.length > 0 && (
        <details>
          <summary>다른 근거 {extra.length}건</summary>
          <ul>
            {extra.map((it, i) => (
              <li key={i}>
                {it.message}
                {it.evidence_source && (
                  <span className={styles.muted}> (출처: {it.evidence_source})</span>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
      <p className={styles.muted}>
        {[edge.source, edge.target]
          .map(productSeq)
          .filter((s): s is string => Boolean(s))
          .map((seq, i) => (
            <a key={seq} href={mfdsUrl(seq)} target="_blank" rel="noreferrer">
              {i > 0 ? " · " : ""}
              {label(`drug:${seq}`)} 허가정보
            </a>
          ))}
      </p>
    </section>
  );
}
