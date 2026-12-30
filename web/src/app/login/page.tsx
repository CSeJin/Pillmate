import Image from "next/image";
import Link from "next/link";
import { Suspense } from "react";
import { LoginForm } from "./LoginForm";
import styles from "./login.module.css";

export default function LoginPage() {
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
        <p className={styles.lead}>
          증상과 복용 중인 약을 알려 주시면 일반의약품과 주의사항을 안내해 드려요.
        </p>
        <Suspense>
          <LoginForm />
        </Suspense>
        <p className={styles.foot}>
          <Link href="/">처음 화면으로</Link>
        </p>
      </div>
    </main>
  );
}
