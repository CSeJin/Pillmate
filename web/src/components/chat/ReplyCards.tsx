import Link from "next/link";
import { hasCards, pharmacyHref, replyGraphHref, type ReplyView } from "@/lib/reply";
import { DrugCheckCard } from "./DrugCheckCard";
import { EmergencyCard } from "./EmergencyCard";
import { PlainMarkdown } from "./PlainMarkdown";
import { RecommendationCard } from "./RecommendationCard";
import styles from "./cards.module.css";

/**
 * 답변 하나. 응급 → 약 확인 → 추천 순으로 카드를 그리고, 구조화 필드가 없을 때만 content(마크다운)를 보여 준다.
 * 응급이 있으면 추천 카드는 그리지 않는다(약 추천 막음).
 */
export function ReplyCards({ reply }: { reply: ReplyView }) {
  const ds = reply.data_sources;
  const graph = replyGraphHref(reply);
  const pharmacy = reply.action?.kind === "pharmacies" ? pharmacyHref(reply.action) : null;

  return (
    <div className={styles.reply}>
      {ds?.emergency && <EmergencyCard data={ds.emergency} content={reply.content} />}
      {ds?.drug_check && <DrugCheckCard data={ds.drug_check} content={reply.content} />}
      {ds?.recommendation && !ds.emergency && (
        <RecommendationCard data={ds.recommendation} content={reply.content} />
      )}
      {!hasCards(reply) && <PlainMarkdown text={reply.content} className={styles.bubble} />}
      {(graph || pharmacy) && (
        <div className={styles.actions}>
          {graph && (
            <Link href={graph} className={styles.actionButton}>
              그래프로 보기
            </Link>
          )}
          {pharmacy && (
            <Link href={pharmacy} className={styles.actionButton}>
              약국 찾기
            </Link>
          )}
        </div>
      )}
      {hasCards(reply) && reply.data_version && (
        <p className={styles.dataVersion}>데이터 기준일 {reply.data_version}</p>
      )}
    </div>
  );
}
