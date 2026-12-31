import { RISK_TONE, riskStyle } from "@/lib/risk";
import {
  CLASS_BADGE,
  REVIEW_BADGE,
  findingTag,
  mfdsUrl,
  needsReviewBadge,
  verdictText,
  type DrugCheck,
} from "@/lib/reply";
import styles from "./cards.module.css";

/**
 * 약 확인 판정 카드 (data_sources.drug_check).
 * 위험도·판단 근거·출처는 접지 않는다. 허가정보 조항(관련 주의사항)만 접는다.
 */
export function DrugCheckCard({ data, content }: { data: DrugCheck; content: string }) {
  const tone = RISK_TONE[data.risk_label];
  const restrictionLines =
    data.restriction_lines?.length || !data.restrictions.length
      ? (data.restriction_lines ?? [])
      : data.restrictions.map((r) => ({ ...r, text: r.message }));
  const conditionalLines =
    data.conditional_lines?.length || !data.conditional_restrictions.length
      ? (data.conditional_lines ?? [])
      : data.conditional_restrictions.map((r) => ({
          ...r,
          label: r.group ? `${r.group}에 해당한다면` : null,
          text: r.message,
        }));
  const notes = data.notes ?? [];
  // 짧게 줄인 DUR 사유의 원문 (#173): 같은 원문은 한 번만
  const fullReasons = data.restrictions.filter(
    (r, i, all) => r.message_full && all.findIndex((x) => x.message_full === r.message_full) === i,
  );
  const hasReasons = data.findings.length + restrictionLines.length + notes.length > 0;

  return (
    <article className={`${styles.card} ${styles[`tone-${tone}`]}`} aria-label="약 확인 결과">
      <header className={styles.verdictHead}>
        <span className={styles.riskBadge} style={riskStyle(data.risk_label)}>
          위험도 {data.risk_label}
        </span>
        <p className={styles.verdict}>{verdictText(data, content)}</p>
      </header>

      {hasReasons && (
        <section aria-label="판단 근거">
          <h3 className={styles.sectionTitle}>판단 근거</h3>
          <ul className={styles.reasons}>
            {data.findings.map((f, i) => (
              <li key={`f${i}`} className={styles.reason}>
                <span className={styles.tags}>
                  <span className={f.level === "ban" ? styles.tagBan : styles.tag}>
                    {findingTag(f)}
                  </span>
                  {f.type === "class_caution" && (
                    <span className={styles.tagSoft}>{CLASS_BADGE}</span>
                  )}
                  {needsReviewBadge(f) && <span className={styles.tagReview}>{REVIEW_BADGE}</span>}
                </span>
                <span>{f.message}</span>
                {f.source && <span className={styles.source}>출처: {f.source}</span>}
              </li>
            ))}
            {restrictionLines.map((r, i) => (
              <li key={`r${i}`} className={styles.reason}>
                <span className={styles.tags}>
                  <span className={r.level === "ban" ? styles.tagBan : styles.tag}>{r.group}</span>
                </span>
                <span>{r.text}</span>
                {r.source && <span className={styles.source}>출처: {r.source}</span>}
              </li>
            ))}
            {fullReasons.length > 0 && (
              <li className={styles.reason}>
                <details>
                  <summary>DUR 사유 원문</summary>
                  <ul>
                    {fullReasons.map((r, i) => (
                      <li key={`f${i}`}>
                        {r.ingredient ? `${r.ingredient}: ` : ""}
                        {r.message_full}
                      </li>
                    ))}
                  </ul>
                </details>
              </li>
            )}
            {notes.map((n, i) => (
              <li key={`n${i}`} className={styles.reason}>
                <span>{n}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {data.advice?.length ? (
        <section aria-label="대신 이렇게 하세요">
          <h3 className={styles.sectionTitle}>대신 이렇게 하세요</h3>
          <ul className={styles.list}>
            {data.advice.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        </section>
      ) : null}

      {conditionalLines.length > 0 && (
        <section aria-label="참고 (해당되는 경우)">
          <h3 className={styles.sectionTitle}>참고 (해당되는 경우)</h3>
          <ul className={styles.list}>
            {conditionalLines.map((r, i) => (
              <li key={i}>
                {r.label && <strong>{r.label}: </strong>}
                {r.text}
                {r.source && <span className={styles.source}> (출처: {r.source})</span>}
              </li>
            ))}
          </ul>
        </section>
      )}

      {data.evidence.length > 0 && (
        <details className={styles.fold}>
          <summary>관련 주의사항 (의약품 허가정보)</summary>
          <ul className={styles.list}>
            {data.evidence.map((e, i) => (
              <li key={i}>
                <strong>{e.label}</strong>
                {e.product && <span className={styles.source}> — {e.product}</span>}: {e.text}
              </li>
            ))}
          </ul>
        </details>
      )}

      {data.cited_products.length > 0 && (
        <section className={styles.sources} aria-label="출처">
          <span className={styles.sourcesLabel}>출처</span>
          <ul>
            {data.cited_products.map((p) => (
              <li key={p.item_seq}>
                <a href={mfdsUrl(p.item_seq)} target="_blank" rel="noreferrer">
                  {p.name}
                </a>{" "}
                <span className={styles.source}>
                  (품목기준코드 {p.item_seq}, 식약처 의약품 허가정보)
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
