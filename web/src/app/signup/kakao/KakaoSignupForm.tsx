"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ConsentFieldset, allConsented, consentBody } from "@/components/ConsentFieldset";
import { ApiError, DEFAULT_MESSAGES } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { kakaoApi, kakaoStartHref } from "@/lib/kakao";
import { safeNext } from "@/lib/next-path";
import { accountApi, type Policies } from "@/lib/profile";
import styles from "../../login/login.module.css";

/** 카카오로 처음 들어온 사람: 동의 3종을 받은 뒤에 계정을 만든다 (#182) */
export function KakaoSignupForm() {
  const { adopt } = useAuth();
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const [nickname, setNickname] = useState<string | null>(null);
  const [expired, setExpired] = useState(false);
  const [policies, setPolicies] = useState<Policies | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [agreed, setAgreed] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    kakaoApi
      .pending()
      .then((p) => setNickname(p.display_name))
      .catch((e: unknown) => {
        // 404만 만료. 서버·DB 오류는 그 문장을 보여 준다 (만료로 보이면 원인을 못 찾는다)
        if (e instanceof ApiError && e.status === 404) setExpired(true);
        else setError(e instanceof ApiError ? e.message : DEFAULT_MESSAGES.server);
      });
    accountApi
      .policies()
      .then(setPolicies)
      .catch((e: unknown) =>
        setLoadError(e instanceof ApiError ? e.message : DEFAULT_MESSAGES.server),
      );
  }, []);

  const ready = allConsented(policies, agreed);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!policies || !ready) return;
    setError(null);
    setPending(true);
    try {
      adopt(await kakaoApi.signup(consentBody(policies)));
      router.replace(next === "/chat" ? "/profile?welcome=1" : next);
    } catch (err) {
      setPending(false);
      if (err instanceof ApiError && err.status === 404) setExpired(true);
      else setError(err instanceof ApiError ? err.message : DEFAULT_MESSAGES.server);
    }
  }

  if (expired) {
    return (
      <div className={styles.form}>
        <p role="alert" className={styles.notice}>
          카카오 로그인 정보가 만료되었습니다(10분). 다시 시작해 주세요.
        </p>
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- API 경로 */}
        <a className={styles.kakao} href={kakaoStartHref(next)}>
          카카오로 다시 시작하기
        </a>
        <p className={styles.switch}>
          <Link href="/login">로그인 화면으로</Link>
        </p>
      </div>
    );
  }

  return (
    <form className={styles.form} onSubmit={onSubmit} noValidate>
      <p className={styles.notice}>
        {nickname ? `${nickname}님, ` : ""}카카오 계정으로 처음 오셨어요. 아래 동의 뒤 가입이
        끝납니다. 카카오 회원번호와 닉네임만 저장합니다.
      </p>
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
        {pending ? "가입 중…" : "동의하고 시작하기"}
      </button>
      <p className={styles.switch}>
        <Link href="/login">취소</Link>
      </p>
    </form>
  );
}
