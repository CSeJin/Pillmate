"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ApiError, DEFAULT_MESSAGES } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ConsentFieldset, allConsented, consentBody } from "@/components/ConsentFieldset";
import { KakaoButton } from "@/components/KakaoButton";
import { MIN_PASSWORD, accountApi, type Policies } from "@/lib/profile";
import styles from "../login/login.module.css";

export function SignupForm() {
  const { status, login } = useAuth();
  const router = useRouter();
  const [policies, setPolicies] = useState<Policies | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [agreed, setAgreed] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    if (status === "authenticated" && !pending) router.replace("/chat");
  }, [status, pending, router]);

  useEffect(() => {
    accountApi
      .policies()
      .then(setPolicies)
      .catch((e: unknown) =>
        setLoadError(e instanceof ApiError ? e.message : DEFAULT_MESSAGES.server),
      );
  }, []);

  const allAgreed = allConsented(policies, agreed);
  const tooShort = password.length > 0 && password.length < MIN_PASSWORD;
  const mismatch = confirm.length > 0 && confirm !== password;
  const ready = Boolean(
    email && password.length >= MIN_PASSWORD && confirm === password && allAgreed,
  );

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!policies || !ready) return;
    setError(null);
    setPending(true);
    try {
      await accountApi.signup(email, password, consentBody(policies));
      await login(email, password);
      router.replace("/profile?welcome=1");
    } catch (err) {
      setPending(false);
      if (err instanceof ApiError && err.status === 409)
        setError("이미 가입된 이메일입니다. 로그인해 주세요.");
      else setError(err instanceof ApiError ? err.message : DEFAULT_MESSAGES.server);
    }
  }

  return (
    <form className={styles.form} onSubmit={onSubmit} noValidate>
      <KakaoButton next="/profile?welcome=1" />
      <p className={styles.divider}>또는 이메일로 가입</p>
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
        비밀번호 ({MIN_PASSWORD}자 이상)
        <input
          type="password"
          name="new-password"
          autoComplete="new-password"
          required
          minLength={MIN_PASSWORD}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          aria-invalid={tooShort || undefined}
        />
      </label>
      {tooShort && <p className={styles.hint}>비밀번호는 {MIN_PASSWORD}자 이상이어야 합니다.</p>}
      <label className={styles.field}>
        비밀번호 확인
        <input
          type="password"
          name="confirm-password"
          autoComplete="new-password"
          required
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          aria-invalid={mismatch || undefined}
        />
      </label>
      {mismatch && <p className={styles.hint}>비밀번호가 서로 다릅니다.</p>}

      <ConsentFieldset
        policies={policies}
        loadError={loadError}
        agreed={agreed}
        onChange={setAgreed}
      />

      {error && (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      )}
      <button type="submit" className={styles.submit} disabled={pending || !ready}>
        {pending ? "가입 중…" : "회원가입"}
      </button>
      <p className={styles.switch}>
        이미 계정이 있나요? <Link href="/login">로그인</Link>
      </p>
    </form>
  );
}
