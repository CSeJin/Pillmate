import Image from "next/image";
import Link from "next/link";
import { CAUTION } from "@/lib/copy";
import styles from "./home.module.css";

export default function Home() {
  return (
    <div className={styles.page}>
      <section className={styles.hero}>
        <div className={styles.copy}>
          <h1 className={styles.title}>
            <Image
              unoptimized
              src="/brand/wordmark.png"
              alt="Pillmate"
              width={1865}
              height={284}
              priority
              className={styles.wordmark}
            />
          </h1>
          <p>
            Pillmate는 증상과 복용 중인 약을 알려 주시면 맞는 <strong>일반의약품</strong>을 찾아
            드리는 복약 상담 서비스입니다.
          </p>
          <p>
            식약처 허가정보와 DUR 병용금기를 근거로, 함께 먹으면 안 되는 약과 나이·임신 등에 맞지
            않는 약을 먼저 걸러 내고 판단 근거와 출처를 함께 보여 드려요.
          </p>
          <p>지금 불편한 증상을 말씀해 주시고 상담해 보세요.</p>
          <Link href="/chat" className={styles.cta}>
            상담 시작하기
          </Link>
        </div>
        <div className={styles.art}>
          <Image
            unoptimized
            src="/brand/capsule.png"
            alt=""
            width={443}
            height={965}
            className={styles.capsule}
            priority
          />
        </div>
      </section>
      <aside className={styles.caution} aria-label="주의">
        <strong>주의</strong>
        <p>{CAUTION}</p>
      </aside>
    </div>
  );
}
