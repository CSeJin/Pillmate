import { kakaoStartHref } from "@/lib/kakao";
import styles from "@/app/login/login.module.css";

/** 카카오 로그인 버튼. 일반 링크(전체 페이지 이동): 백엔드가 카카오 인가 화면으로 보낸다 (#182) */
export function KakaoButton({
  next,
  label = "카카오로 시작하기",
}: {
  next: string;
  label?: string;
}) {
  return (
    // eslint-disable-next-line @next/next/no-html-link-for-pages -- API 경로라 Next 라우팅을 타지 않는다
    <a className={styles.kakao} href={kakaoStartHref(next)}>
      <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24">
        <path
          fill="currentColor"
          d="M12 3C6.48 3 2 6.58 2 11c0 2.85 1.87 5.35 4.68 6.77l-.95 3.48c-.08.3.26.54.52.37l4.13-2.73c.53.06 1.07.11 1.62.11 5.52 0 10-3.58 10-8S17.52 3 12 3z"
        />
      </svg>
      {label}
    </a>
  );
}
