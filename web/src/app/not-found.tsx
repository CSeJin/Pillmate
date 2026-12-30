import Image from "next/image";
import Link from "next/link";
import styles from "./login/login.module.css";

export default function NotFound() {
  return (
    <main className={styles.page}>
      <div className={styles.card}>
        <h1 className={styles.logo}>
          <Image unoptimized src="/brand/wordmark.png" alt="Pillmate" width={1865} height={284} />
        </h1>
        <p className={styles.lead}>
          찾는 화면이 없습니다. 주소를 확인하거나 처음 화면에서 다시 시작해 주세요.
        </p>
        <Link
          href="/"
          className={styles.submit}
          style={{ display: "block", textAlign: "center", textDecoration: "none" }}
        >
          처음 화면으로
        </Link>
      </div>
    </main>
  );
}
