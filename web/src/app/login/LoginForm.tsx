"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { KakaoButton } from "@/components/KakaoButton";
import { ApiError, DEFAULT_MESSAGES } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { KAKAO_MESSAGES } from "@/lib/kakao";
import { safeNext } from "@/lib/next-path";
import styles from "./login.module.css";

export function LoginForm() {
  const { status, login } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const next = safeNext(params.get("next"));
  const kakaoNotice = KAKAO_MESSAGES[params.get("kakao") ?? ""];
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    if (status === "authenticated") router.replace(next);
  }, [status, router, next]);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setPending(true);
    try {
      await login(email, password);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : DEFAULT_MESSAGES.server);
    } finally {
      setPending(false);
    }
  }

  return (
    <form className={styles.form} onSubmit={onSubmit} noValidate>
      {kakaoNotice && (
        <p role={kakaoNotice.ok ? "status" : "alert"} className={styles.notice}>
          {kakaoNotice.text}
        </p>
      )}
      <KakaoButton next={next} />
      <p className={styles.divider}>또는 이메일로</p>
      <label className={styles.field}>
        이메일
        <input
          type="email"
          name="email"
          autoComplete="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
      </label>
      <label className={styles.field}>
        비밀번호
        <input
          type="password"
          name="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </label>
      {error && (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      )}
      <button type="submit" className={styles.submit} disabled={pending || !email || !password}>
        {pending ? "로그인 중…" : "로그인"}
      </button>
      <p className={styles.switch}>
        처음이신가요? <Link href="/signup">회원가입</Link>
      </p>
    </form>
  );
}
