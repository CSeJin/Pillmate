import { EMERGENCY_LEVEL_LABEL, type Emergency } from "@/lib/reply";
import { PlainMarkdown } from "./PlainMarkdown";
import styles from "./cards.module.css";

/** 응급 판정 (data_sources.emergency). 답변 맨 위에 고정하고 약 추천은 보여 주지 않는다 */
export function EmergencyCard({ data, content }: { data: Emergency; content: string }) {
  const structured = Boolean(data.action || data.actions.length);
  const level = data.level ? EMERGENCY_LEVEL_LABEL[data.level] : "상담 필요";
  return (
    <article className={`${styles.card} ${styles.emergency}`} role="alert" aria-label="응급 안내">
      <header className={styles.verdictHead}>
        <span
          className={styles.riskBadge}
          style={{ color: "var(--risk-ban-fg)", background: "var(--risk-ban-bg)" }}
        >
          {level}
        </span>
        {data.action && <p className={styles.verdict}>{data.action}</p>}
      </header>
      {!structured && <PlainMarkdown text={content} className={styles.body} />}
      {data.signals.length > 0 && (
        <p>
          <strong>감지된 위험 증상</strong> {data.signals.join(", ")}
        </p>
      )}
      {data.actions.length > 0 && (
        <section aria-label="지금 하실 일">
          <h3 className={styles.sectionTitle}>지금 하실 일</h3>
          <ol className={styles.list}>
            {data.actions.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ol>
        </section>
      )}
      {data.reasons.length > 0 && (
        <section aria-label="판단 이유">
          <h3 className={styles.sectionTitle}>판단 이유</h3>
          <ul className={styles.list}>
            {data.reasons.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
