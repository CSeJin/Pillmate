import Image from "next/image";
import Link from "next/link";
import { Suspense } from "react";
import { KakaoSignupForm } from "./KakaoSignupForm";
import styles from "../../login/login.module.css";

export default function KakaoSignupPage() {
  return (
    <main className={styles.page}>
      <div className={styles.card}>
        <h1 className={styles.logo}>
          <Link href="/" aria-label="Pillmate 처음 화면">
            <Image
              unoptimized
              src="/brand/wordmark.png"
              alt="Pillmate"
              width={1865}
              height={284}
              priority
            />
          </Link>
        </h1>
        <p className={styles.lead}>카카오로 시작하기</p>
        <Suspense>
          <KakaoSignupForm />
        </Suspense>
        <p className={styles.foot}>
          <Link href="/">처음 화면으로</Link>
        </p>
      </div>
    </main>
  );
}
