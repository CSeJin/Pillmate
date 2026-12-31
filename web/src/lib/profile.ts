/**
 * 건강 프로필·회원가입·탈퇴 API (#171). 응답 모양은 backend/api/user.py, backend/api/auth.py.
 * 프로필은 새 상담을 시작할 때 엔진 대화 상태에 들어간다 (backend/services/chats.py create).
 */
import type { components } from "@/api/pillmate-api";
import { request } from "@/lib/api";

export type Status = "unknown" | "none" | "known";
export type Pregnancy = "unknown" | "no" | "yes";
export type Gender = "male" | "female" | "other" | "unspecified";
export type Medication = { drug_id: string; name: string };

export type Profile = {
  gender: Gender;
  age: number | null;
  age_recorded_at?: string | null;
  allergy_status: Status;
  medication_status: Status;
  pregnancy_status: Pregnancy;
  condition_status: Status;
  allergies: string[];
  medications: Medication[];
  conditions: string[];
  version: number;
};

export type ProfileUpdate = components["schemas"]["ProfileUpdate"];
export type Policies = { version: string; policies: Record<string, string>; demo?: boolean };

/**
 * 기저질환 빠른 선택. "간 질환"·"위·십이지장 궤양"은 판정 규칙(data/safety_rules.json conditions)이
 * 알아듣는 표현이다 (tests/test_profile_conditions.py가 확인). 그 밖의 이름도 저장·전달된다.
 */
export const CONDITION_PRESETS = [
  "간 질환",
  "위·십이지장 궤양",
  "신장 질환",
  "고혈압",
  "당뇨",
  "심혈관계 질환",
  "천식",
  "수유 중",
] as const;

export const POLICY_TITLES: Record<string, string> = {
  terms: "이용약관",
  privacy: "개인정보 처리",
  health_data: "건강정보 처리",
};

export const profileApi = {
  get: () => request<Profile>("/api/users/me/profile"),
  save: (body: ProfileUpdate) => request<Profile>("/api/users/me/profile", { method: "PUT", body }),
  searchMedications: (q: string, signal?: AbortSignal) =>
    request<{ items: Medication[] }>(
      `/api/users/me/medications/search?q=${encodeURIComponent(q)}`,
      {
        signal,
      },
    ),
  /** 비밀번호가 있는 계정은 password, 카카오 전용 계정은 confirm '탈퇴' (#182) */
  deleteAccount: (body: { password?: string; confirm?: string }) =>
    request<void>("/api/users/me", { method: "DELETE", body }),
};

export const accountApi = {
  policies: () => request<Policies>("/api/auth/policies"),
  signup: (email: string, password: string, consents: Record<string, string>) =>
    request<{ id: string; email: string }>("/api/auth/signup", {
      method: "POST",
      body: { email, password, consents },
    }),
};

/** 프로필 → 저장 요청. 목록이 비면 '있음'을 쓰지 않는다 (서버 검증과 같은 규칙) */
export function toUpdate(p: Profile): ProfileUpdate {
  const status = (s: Status, items: unknown[]): Status =>
    items.length ? "known" : s === "known" ? "unknown" : s;
  return {
    gender: p.gender,
    age: p.age,
    allergy_status: status(p.allergy_status, p.allergies),
    medication_status: status(p.medication_status, p.medications),
    condition_status: status(p.condition_status, p.conditions),
    pregnancy_status: p.gender === "male" ? "unknown" : p.pregnancy_status,
    allergies: p.allergies,
    medications: p.medications.map((m) => ({ drug_id: m.drug_id, name: m.name })),
    conditions: p.conditions,
    version: p.version,
  };
}

export const MIN_PASSWORD = 10;
