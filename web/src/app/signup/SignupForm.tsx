"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ApiError, DEFAULT_MESSAGES } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { MIN_PASSWORD, POLICY_TITLES, accountApi, type Policies } from "@/lib/profile";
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

  const kinds = policies ? Object.keys(policies.policies) : [];
  const allAgreed = kinds.length > 0 && kinds.every((k) => agreed[k]);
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
      await accountApi.signup(
        email,
        password,
        Object.fromEntries(kinds.map((k) => [k, policies.version])),
      );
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

      <fieldset className={styles.consents}>
        <legend>동의 (모두 필수)</legend>
        {loadError && (
          <p role="alert" className={styles.error}>
            {loadError}
          </p>
        )}
        {policies?.demo && <p className={styles.hint}>졸업 프로젝트 시연용 서비스입니다.</p>}
        {kinds.map((k) => (
          <div key={k} className={styles.consent}>
            <label>
              <input
                type="checkbox"
                checked={Boolean(agreed[k])}
                onChange={(e) => setAgreed((cur) => ({ ...cur, [k]: e.target.checked }))}
              />
              {POLICY_TITLES[k] ?? k}에 동의합니다
            </label>
            <p className={styles.policyText}>{policies!.policies[k]}</p>
          </div>
        ))}
        {kinds.length > 1 && (
          <label className={styles.agreeAll}>
            <input
              type="checkbox"
              checked={allAgreed}
              onChange={(e) =>
                setAgreed(Object.fromEntries(kinds.map((k) => [k, e.target.checked])))
              }
            />
            모두 동의
          </label>
        )}
      </fieldset>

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
