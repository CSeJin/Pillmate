export type NavItem = { href: string; label: string };

/** 왼쪽 메뉴. 로그인 보호 경로는 src/proxy.ts의 matcher와 같아야 한다 (nav.test.ts) */
export const NAV_ITEMS: readonly NavItem[] = [
  { href: "/chat", label: "채팅" },
  { href: "/graph", label: "상호작용 그래프 조회" },
  { href: "/pharmacy", label: "약국 조회" },
  { href: "/profile", label: "건강 프로필" },
];
