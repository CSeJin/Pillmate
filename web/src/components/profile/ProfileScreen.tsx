"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ApiError, DEFAULT_MESSAGES } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { KAKAO_MESSAGES, kakaoStartHref } from "@/lib/kakao";
import {
  CONDITION_PRESETS,
  profileApi,
  toUpdate,
  type Gender,
  type Medication,
  type Pregnancy,
  type Profile,
  type Status,
} from "@/lib/profile";
import styles from "./ProfileScreen.module.css";

const STATUS_LABEL: Record<Status, string> = {
  unknown: "모름·입력 안 함",
  none: "없음",
  known: "있음",
};
const GENDERS: [Gender, string][] = [
  ["unspecified", "선택 안 함"],
  ["female", "여성"],
  ["male", "남성"],
  ["other", "기타"],
];
const PREGNANCY: [Pregnancy, string][] = [
  ["unknown", "모름·입력 안 함"],
  ["no", "아니요"],
  ["yes", "예 (임신 중)"],
];

const errorText = (e: unknown) => (e instanceof ApiError ? e.message : DEFAULT_MESSAGES.server);

function StatusPicker({
  name,
  value,
  onChange,
}: {
  name: string;
  value: Status;
  onChange: (s: Status) => void;
}) {
  return (
    <div className={styles.segment} role="radiogroup" aria-label={`${name} 여부`}>
      {(Object.keys(STATUS_LABEL) as Status[]).map((s) => (
        <label key={s} className={value === s ? styles.segOn : undefined}>
          <input type="radio" name={name} checked={value === s} onChange={() => onChange(s)} />
          {STATUS_LABEL[s]}
        </label>
      ))}
    </div>
  );
}

function Tags({
  label,
  items,
  onRemove,
}: {
  label: string;
  items: string[];
  onRemove: (i: number) => void;
}) {
  if (!items.length) return null;
  return (
    <ul className={styles.tags} aria-label={label}>
      {items.map((t, i) => (
        <li key={t}>
          {t}
          <button type="button" aria-label={`${t} 빼기`} onClick={() => onRemove(i)}>
            ×
          </button>
        </li>
      ))}
    </ul>
  );
}

function TextAdder({
  label,
  placeholder,
  onAdd,
}: {
  label: string;
  placeholder: string;
  onAdd: (v: string) => void;
}) {
  const [value, setValue] = useState("");
  const submit = () => {
    if (value.trim()) onAdd(value.trim());
    setValue("");
  };
  return (
    <div className={styles.adder}>
      <input
        aria-label={label}
        value={value}
        placeholder={placeholder}
        maxLength={200}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submit();
          }
        }}
      />
      <button type="button" onClick={submit} disabled={!value.trim()}>
        추가
      </button>
    </div>
  );
}

function MedicationAdder({
  chosen,
  onAdd,
}: {
  chosen: Medication[];
  onAdd: (m: Medication) => void;
}) {
  const [q, setQ] = useState("");
  const [state, setState] = useState<{ q: string; items: Medication[]; error?: string } | null>(
    null,
  );
  const query = q.trim();
  useEffect(() => {
    if (query.length < 2) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      profileApi
        .searchMedications(query, controller.signal)
        .then((res) => setState({ q: query, items: res.items }))
        .catch((e: unknown) => {
          if (!controller.signal.aborted) setState({ q: query, items: [], error: errorText(e) });
        });
    }, 300);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query]);
  const current = query.length >= 2 && state?.q === query ? state : null;
  const ids = new Set(chosen.map((m) => m.drug_id));
  return (
    <div className={styles.search}>
      <input
        aria-label="복용약 검색"
        value={q}
        placeholder="제품명으로 검색 (예: 쿠파린)"
        onChange={(e) => setQ(e.target.value)}
        autoComplete="off"
      />
      {query.length >= 2 && (
        <div className={styles.hits} role="listbox" aria-label="복용약 검색 결과">
          {!current ? (
            <p className={styles.note}>검색 중…</p>
          ) : current.error ? (
            <p role="alert" className={styles.note}>
              {current.error}
            </p>
          ) : current.items.length === 0 ? (
            <p className={styles.note}>&lsquo;{query}&rsquo;에 맞는 제품을 찾지 못했습니다.</p>
          ) : (
            current.items.map((m) => (
              <button
                key={m.drug_id}
                type="button"
                role="option"
                aria-selected={false}
                disabled={ids.has(m.drug_id)}
                onClick={() => {
                  onAdd(m);
                  setQ("");
                }}
              >
                {m.name}
                {ids.has(m.drug_id) && <span className={styles.muted}> 추가됨</span>}
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}

export function ProfileScreen() {
  const params = useSearchParams();
  const welcome = params.get("welcome") === "1";
  const kakaoNotice = KAKAO_MESSAGES[params.get("kakao") ?? ""];
  const router = useRouter();
  const { logout, member } = useAuth();
  const hasPassword = member?.has_password !== false;
  const kakaoLinked = Boolean(member?.providers?.includes("kakao"));
  const [draft, setDraft] = useState<Profile | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{
    kind: "ok" | "error" | "conflict";
    text: string;
  } | null>(null);
  const [password, setPassword] = useState("");
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let alive = true;
    profileApi
      .get()
      .then((p) => {
        if (!alive) return;
        setDraft({
          ...p,
          conditions: p.conditions ?? [],
          pregnancy_status: p.pregnancy_status ?? "unknown",
          condition_status: p.condition_status ?? "unknown",
        });
        setLoadError(null);
      })
      .catch((e: unknown) => alive && setLoadError(errorText(e)));
    return () => {
      alive = false;
    };
  }, [reloadKey]);

  if (loadError) {
    return (
      <section className={styles.page}>
        <h1 className={styles.title}>건강 프로필</h1>
        <p role="alert" className={styles.error}>
          {loadError}
        </p>
      </section>
    );
  }
  if (!draft) {
    return (
      <section className={styles.page}>
        <h1 className={styles.title}>건강 프로필</h1>
        <p className={styles.muted}>불러오는 중…</p>
      </section>
    );
  }

  const p = draft;
  const set = (patch: Partial<Profile>) => {
    setDraft({ ...p, ...patch });
    setMessage(null);
  };
  const setStatus = (key: "allergy" | "medication" | "condition", s: Status) => {
    const list =
      key === "allergy" ? "allergies" : key === "medication" ? "medications" : "conditions";
    set({ [`${key}_status`]: s, ...(s === "known" ? {} : { [list]: [] }) } as Partial<Profile>);
  };
  const addText = (list: "allergies" | "conditions", value: string) => {
    if (p[list].some((x) => x.toLowerCase() === value.toLowerCase())) return;
    set({
      [list]: [...p[list], value],
      [list === "allergies" ? "allergy_status" : "condition_status"]: "known",
    } as Partial<Profile>);
  };
  const removeText = (list: "allergies" | "conditions", i: number) =>
    set({ [list]: p[list].filter((_, j) => j !== i) } as Partial<Profile>);

  async function save() {
    setSaving(true);
    setMessage(null);
    try {
      const saved = await profileApi.save(toUpdate(p));
      setDraft({ ...saved, conditions: saved.conditions ?? [] });
      setMessage({
        kind: "ok",
        text: "저장했습니다. 새 상담부터 반영되고, 진행 중인 상담에서는 다음 질문 때 반영 여부를 묻습니다.",
      });
    } catch (e) {
      if (e instanceof ApiError && e.kind === "conflict") {
        setMessage({ kind: "conflict", text: e.message });
      } else setMessage({ kind: "error", text: errorText(e) });
    } finally {
      setSaving(false);
    }
  }

  async function removeAccount() {
    if (hasPassword ? !password : password.trim() !== "탈퇴") return;
    if (
      !window.confirm(
        "계정과 상담 기록, 건강 프로필이 모두 삭제되며 되돌릴 수 없습니다. 탈퇴할까요?",
      )
    )
      return;
    setDeleteError(null);
    try {
      await profileApi.deleteAccount(hasPassword ? { password } : { confirm: password.trim() });
      await logout().catch(() => undefined);
      router.replace("/");
    } catch (e) {
      setDeleteError(errorText(e));
    }
  }

  return (
    <section className={styles.page} aria-label="건강 프로필">
      <h1 className={styles.title}>건강 프로필</h1>
      {welcome && (
        <p className={styles.welcome}>
          가입을 환영합니다. 아래 정보를 적어 두면 약을 확인·추천할 때 자동으로 반영돼요. 모르는
          항목은 비워 두셔도 됩니다.
        </p>
      )}
      <p className={styles.muted}>
        나이·임신 여부·기저질환·알레르기·복용약은 병용금기와 환자군 주의(노인·소아·임부)를 판정하는
        데 쓰입니다.
      </p>

      <fieldset className={styles.card}>
        <legend>기본 정보</legend>
        <div className={styles.row}>
          <label className={styles.field}>
            나이 (만)
            <input
              type="number"
              inputMode="numeric"
              min={0}
              max={120}
              value={p.age ?? ""}
              placeholder="모름"
              onChange={(e) => {
                const v = e.target.value;
                set({ age: v === "" ? null : Math.max(0, Math.min(120, Math.trunc(Number(v)))) });
              }}
            />
          </label>
          <label className={styles.field}>
            성별
            <select value={p.gender} onChange={(e) => set({ gender: e.target.value as Gender })}>
              {GENDERS.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </label>
        </div>
        {p.gender !== "male" && (
          <div className={styles.field}>
            임신 여부
            <div className={styles.segment} role="radiogroup" aria-label="임신 여부">
              {PREGNANCY.map(([v, l]) => (
                <label key={v} className={p.pregnancy_status === v ? styles.segOn : undefined}>
                  <input
                    type="radio"
                    name="pregnancy"
                    checked={p.pregnancy_status === v}
                    onChange={() => set({ pregnancy_status: v })}
                  />
                  {l}
                </label>
              ))}
            </div>
          </div>
        )}
      </fieldset>

      <fieldset className={styles.card}>
        <legend>기저질환</legend>
        <StatusPicker
          name="기저질환"
          value={p.condition_status}
          onChange={(s) => setStatus("condition", s)}
        />
        <div className={styles.presets} aria-label="자주 고르는 기저질환">
          {CONDITION_PRESETS.map((c) => {
            const on = p.conditions.includes(c);
            return (
              <button
                key={c}
                type="button"
                aria-pressed={on}
                className={on ? styles.presetOn : styles.preset}
                onClick={() =>
                  on ? removeText("conditions", p.conditions.indexOf(c)) : addText("conditions", c)
                }
              >
                {c}
              </button>
            );
          })}
        </div>
        <Tags
          label="입력한 기저질환"
          items={p.conditions.filter((c) => !(CONDITION_PRESETS as readonly string[]).includes(c))}
          onRemove={(i) => {
            const custom = p.conditions.filter(
              (c) => !(CONDITION_PRESETS as readonly string[]).includes(c),
            );
            removeText("conditions", p.conditions.indexOf(custom[i]));
          }}
        />
        <TextAdder
          label="기저질환 직접 입력"
          placeholder="그 밖의 질환 (예: 녹내장)"
          onAdd={(v) => addText("conditions", v)}
        />
      </fieldset>

      <fieldset className={styles.card}>
        <legend>알레르기</legend>
        <StatusPicker
          name="알레르기"
          value={p.allergy_status}
          onChange={(s) => setStatus("allergy", s)}
        />
        <Tags
          label="알레르기 목록"
          items={p.allergies}
          onRemove={(i) => removeText("allergies", i)}
        />
        <TextAdder
          label="알레르기 추가"
          placeholder="약 이름이나 성분 (예: 아스피린, 페니실린)"
          onAdd={(v) => addText("allergies", v)}
        />
      </fieldset>

      <fieldset className={styles.card}>
        <legend>복용 중인 약</legend>
        <StatusPicker
          name="복용약"
          value={p.medication_status}
          onChange={(s) => setStatus("medication", s)}
        />
        {p.medications.length > 0 && (
          <ul className={styles.tags} aria-label="복용약 목록">
            {p.medications.map((m) => (
              <li key={m.drug_id}>
                {m.name || m.drug_id}
                <button
                  type="button"
                  aria-label={`${m.name || m.drug_id} 빼기`}
                  onClick={() =>
                    set({ medications: p.medications.filter((x) => x.drug_id !== m.drug_id) })
                  }
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
        <MedicationAdder
          chosen={p.medications}
          onAdd={(m) => set({ medications: [...p.medications, m], medication_status: "known" })}
        />
      </fieldset>

      <div className={styles.actions}>
        <button
          type="button"
          className={styles.primary}
          onClick={() => void save()}
          disabled={saving}
        >
          {saving ? "저장 중…" : "저장"}
        </button>
        {message && (
          <p
            role={message.kind === "ok" ? "status" : "alert"}
            className={message.kind === "ok" ? styles.ok : styles.error}
          >
            {message.text}
            {message.kind === "conflict" && (
              <button
                type="button"
                className={styles.linkButton}
                onClick={() => setReloadKey((k) => k + 1)}
              >
                최신 설정 불러오기
              </button>
            )}
          </p>
        )}
      </div>

      <fieldset className={styles.card}>
        <legend>로그인 연결</legend>
        {kakaoNotice && (
          <p
            role={kakaoNotice.ok ? "status" : "alert"}
            className={kakaoNotice.ok ? styles.ok : styles.error}
          >
            {kakaoNotice.text}
          </p>
        )}
        {kakaoLinked ? (
          <p className={styles.muted}>카카오 계정이 연결되어 있습니다.</p>
        ) : (
          <>
            <p className={styles.muted}>
              카카오를 연결하면 이메일과 카카오 두 방법으로 로그인할 수 있어요. 같은 이메일이라도
              자동으로 연결하지 않습니다.
            </p>
            {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- API 경로 */}
            <a className={styles.kakaoLink} href={kakaoStartHref("/profile", true)}>
              카카오 연결
            </a>
          </>
        )}
      </fieldset>

      <details className={styles.danger}>
        <summary>회원 탈퇴</summary>
        <p className={styles.muted}>
          계정, 상담 기록, 건강 프로필이 모두 삭제됩니다. 되돌릴 수 없습니다.
          {kakaoLinked && " 카카오 연결도 해제됩니다."}
        </p>
        <div className={styles.adder}>
          <input
            type={hasPassword ? "password" : "text"}
            aria-label={hasPassword ? "탈퇴 확인 비밀번호" : "탈퇴 확인 문구"}
            autoComplete={hasPassword ? "current-password" : "off"}
            placeholder={hasPassword ? "비밀번호" : "'탈퇴'를 입력하세요"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <button
            type="button"
            className={styles.dangerButton}
            onClick={() => void removeAccount()}
            disabled={hasPassword ? !password : password.trim() !== "탈퇴"}
          >
            탈퇴
          </button>
        </div>
        {deleteError && (
          <p role="alert" className={styles.error}>
            {deleteError}
          </p>
        )}
      </details>
    </section>
  );
}
