import { RISK_CAUSE_LABEL, mfdsUrl, type Candidate, type Recommendation } from "@/lib/reply";
import { PlainMarkdown } from "./PlainMarkdown";
import styles from "./cards.module.css";

function ProductName({ c }: { c: Candidate }) {
  return c.item_seq ? (
    <a href={mfdsUrl(c.item_seq)} target="_blank" rel="noreferrer">
      {c.name}
    </a>
  ) : (
    <>{c.name}</>
  );
}

function CautionChips({ c }: { c: Candidate }) {
  const causes =
    c.risk_level === "low"
      ? []
      : c.caution_causes.length
        ? c.caution_causes.map((k) => RISK_CAUSE_LABEL[k])
        : ["주의 필요"];
  const overlap = c.discussed_overlap.length > 0;
  if (!causes.length && !overlap) return null;
  return (
    <span className={styles.tags}>
      {causes.map((label) => (
        <span key={label} className={c.risk_level === "high" ? styles.tagBan : styles.tag}>
          {label}
        </span>
      ))}
      {overlap && (
        <span className={styles.tagSoft}>
          물어보신 약과 성분 겹침({c.discussed_overlap.map((o) => o.drug).join("·")})
        </span>
      )}
    </span>
  );
}

/**
 * 증상 추천 카드 (data_sources.recommendation).
 * 확인 못 한 슬롯·물어본 약·규칙 안내는 맨 위, 한계 안내는 맨 아래에 항상 보인다.
 * 후보가 없으면(no_candidate·safety_unavailable) 서버 문장(content)을 그대로 보여 준다.
 */
export function RecommendationCard({ data, content }: { data: Recommendation; content: string }) {
  const [top, ...others] = data.candidates;
  const notices = [
    data.unverified_notice,
    data.replaced_notice,
    data.discussed_notice,
    data.rule_notice,
  ].filter((n): n is string => Boolean(n));

  if (data.status !== "recommended" || !top) {
    return (
      <article className={`${styles.card} ${styles["tone-unknown"]}`} aria-label="증상 추천 결과">
        <PlainMarkdown text={content} className={styles.body} />
      </article>
    );
  }

  return (
    <article className={styles.card} aria-label="증상 추천 결과">
      {notices.length > 0 && (
        <ul className={styles.notices} aria-label="안내">
          {notices.map((n, i) => (
            <li key={i} className={styles.notice}>
              {n.replace(/^※\s*/, "")}
            </li>
          ))}
        </ul>
      )}

      {data.symptoms.length > 0 && (
        <p className={styles.muted}>
          <strong>{data.symptoms.join(", ")}</strong> 기준으로 찾은 일반의약품 후보입니다.
        </p>
      )}

      <section className={styles.topPick} aria-label="1순위 후보">
        <div className={styles.pickHead}>
          <span className={styles.rankBadge}>1순위</span>
          <h3 className={styles.pickName}>
            <ProductName c={top} />
          </h3>
          <CautionChips c={top} />
        </div>
        {top.ingredients.length > 0 && (
          <p className={styles.muted}>성분: {top.ingredients.join(", ")}</p>
        )}
        {top.matched_symptoms.length > 0 && (
          <p>
            <strong>효능 근거</strong> (허가 효능·효과): {top.matched_symptoms.join(", ")}
          </p>
        )}
        {top.caution_notice?.map((n, i) => (
          <p key={i} className={styles.notice}>
            {n}
          </p>
        ))}
        {top.indications && (
          <details className={styles.fold}>
            <summary>효능·효과</summary>
            <p>{top.indications}</p>
          </details>
        )}
        {top.dosage && (
          <details className={styles.fold}>
            <summary>복용법</summary>
            <p>{top.dosage}</p>
          </details>
        )}
        {top.warnings && (
          <details className={styles.fold}>
            <summary>주의</summary>
            <p>{top.warnings}</p>
          </details>
        )}
      </section>

      {others.length > 0 && (
        <section aria-label="다른 후보">
          <h3 className={styles.sectionTitle}>다른 후보</h3>
          <ol className={styles.others} start={2}>
            {others.map((c) => (
              <li key={`${c.rank}-${c.name}`}>
                <ProductName c={c} /> <CautionChips c={c} />
              </li>
            ))}
          </ol>
          <p className={styles.muted}>&ldquo;다른 약은요?&rdquo;라고 물어보시면 설명해 드려요.</p>
        </section>
      )}

      {data.limit_notice && (
        <p className={styles.limit} role="note">
          {data.limit_notice}
        </p>
      )}
    </article>
  );
}
