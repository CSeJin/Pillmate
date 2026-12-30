"use client";

import type { ProgressEvent } from "@/lib/api";
import { STATUS_LABEL, seconds, stepLabel, type ReasoningTrace } from "@/lib/trace";
import styles from "./TracePanel.module.css";

export type TraceView = {
  /** 아직 답변을 만드는 중 */
  live: boolean;
  events: ProgressEvent[];
  trace: ReasoningTrace | null;
  omitted?: boolean;
};

function Detail({ label, value }: { label: string; value: unknown }) {
  if (value == null) return null;
  if (Array.isArray(value) && value.length === 0) return null;
  if (typeof value === "object" && !Array.isArray(value) && Object.keys(value).length === 0)
    return null;
  return (
    <div className={styles.detail}>
      <span className={styles.detailLabel}>{label}</span>
      <pre>{typeof value === "string" ? value : JSON.stringify(value, null, 2)}</pre>
    </div>
  );
}

/** 오른쪽 사이드 창: 동작 과정(진행 이벤트)과 Reasoning Trace */
export function TracePanel({ view, onClose }: { view: TraceView; onClose: () => void }) {
  const steps = view.trace?.steps ?? [];
  return (
    <aside className={styles.panel} aria-label="동작 과정">
      <header className={styles.head}>
        <h2>동작 과정</h2>
        <button type="button" onClick={onClose} aria-label="동작 과정 닫기">
          ×
        </button>
      </header>

      <section aria-label="진행">
        <h3>진행</h3>
        {view.events.length === 0 ? (
          <p className={styles.muted}>
            {view.live ? "진행 정보를 기다리는 중…" : "저장된 진행 정보가 없습니다."}
          </p>
        ) : (
          <ol className={styles.timeline}>
            {view.events.map((e, i) => {
              const running = view.live && i === view.events.length - 1 && e.type === "stage";
              return (
                <li
                  key={e.seq}
                  className={e.type === "stage" ? styles.stage : styles.step}
                  aria-current={running ? "step" : undefined}
                >
                  <span className={styles.icon} aria-hidden="true">
                    {running ? "⟳" : e.type === "stage" ? "•" : e.status === "warning" ? "!" : "✓"}
                  </span>
                  <span className={styles.what}>
                    {e.type === "stage" ? e.label : stepLabel(e)}
                    {e.type === "step" && e.summary && (
                      <span className={styles.muted}> — {e.summary}</span>
                    )}
                  </span>
                  <span className={styles.time}>{seconds(e.elapsed_ms)}</span>
                </li>
              );
            })}
          </ol>
        )}
      </section>

      {!view.live && (
        <section aria-label="Reasoning Trace">
          <h3>Reasoning Trace</h3>
          {steps.length === 0 ? (
            <p className={styles.muted}>
              {view.omitted
                ? "답변 기록이 길어 상세 Trace가 저장되지 않았습니다."
                : "이 답변에는 상세 Trace가 없습니다."}
            </p>
          ) : (
            <ol className={styles.steps}>
              {steps.map((s, i) => (
                <li key={`${s.step_id}-${s.order ?? i}`}>
                  <details>
                    <summary>
                      <span className={styles.stepName}>{stepLabel(s)}</span>
                      <span className={`${styles.status} ${styles[`status-${s.status}`] ?? ""}`}>
                        {STATUS_LABEL[s.status] ?? s.status}
                      </span>
                      {s.duration_ms ? (
                        <span className={styles.time}>{s.duration_ms}ms</span>
                      ) : null}
                      {s.summary && <span className={styles.stepSummary}>{s.summary}</span>}
                    </summary>
                    <Detail label="판단" value={s.decision} />
                    <Detail label="근거" value={s.evidence} />
                    <Detail label="데이터" value={s.data_sources} />
                    <Detail label="경고" value={s.warnings} />
                  </details>
                </li>
              ))}
            </ol>
          )}
          {view.trace?.disclaimer && <p className={styles.disclaimer}>{view.trace.disclaimer}</p>}
        </section>
      )}
    </aside>
  );
}
