import Image from "next/image";
import Link from "next/link";
import { Suspense } from "react";
import { SignupForm } from "./SignupForm";
import styles from "../login/login.module.css";

export default function SignupPage() {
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
          회원가입 뒤 건강 프로필을 적어 두면 상담할 때마다 다시 말하지 않아도 돼요.
        </p>
        <Suspense>
          <SignupForm />
        </Suspense>
        <p className={styles.foot}>
          <Link href="/">처음 화면으로</Link>
        </p>
      </div>
    </main>
  );
}
