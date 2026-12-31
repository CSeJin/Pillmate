import { request, type Member } from "@/lib/api";

/** 카카오 로그인 시작 주소. 화면 이동(전체 페이지)으로 연다: 백엔드가 카카오 인가 화면으로 보낸다 (#182) */
export function kakaoStartHref(next: string, link = false): string {
  const params = new URLSearchParams({ next });
  if (link) params.set("link", "1");
  return `/api/auth/kakao/start?${params.toString()}`;
}

/** 콜백이 돌려보내는 ?kakao= 값 → 안내 문장 */
export const KAKAO_MESSAGES: Record<string, { ok: boolean; text: string }> = {
  cancelled: { ok: false, text: "카카오 로그인을 취소했습니다." },
  state: { ok: false, text: "카카오 로그인 확인 정보가 맞지 않습니다. 다시 시도해 주세요." },
  failed: { ok: false, text: "카카오 로그인에 실패했습니다. 잠시 후 다시 시도해 주세요." },
  login_required: { ok: false, text: "카카오 연결은 로그인한 뒤에 할 수 있습니다." },
  linked: { ok: true, text: "카카오 계정을 연결했습니다. 이제 카카오로도 로그인할 수 있어요." },
  taken: { ok: false, text: "이 카카오 계정은 이미 다른 Pillmate 계정에 연결되어 있습니다." },
  exists: { ok: false, text: "이미 다른 카카오 계정이 연결되어 있습니다." },
};

export const kakaoApi = {
  pending: () => request<{ display_name: string | null }>("/api/auth/kakao/pending"),
  signup: (consents: Record<string, string>) =>
    request<Member>("/api/auth/kakao/signup", { method: "POST", body: { consents } }),
};
