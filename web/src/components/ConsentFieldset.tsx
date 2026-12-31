import { POLICY_TITLES, type Policies } from "@/lib/profile";
import styles from "@/app/login/login.module.css";

/** 동의 3종 (이메일 가입·카카오 첫 가입 공통, #182) */
export function ConsentFieldset({
  policies,
  loadError,
  agreed,
  onChange,
}: {
  policies: Policies | null;
  loadError: string | null;
  agreed: Record<string, boolean>;
  onChange: (next: Record<string, boolean>) => void;
}) {
  const kinds = policies ? Object.keys(policies.policies) : [];
  const allAgreed = kinds.length > 0 && kinds.every((k) => agreed[k]);
  return (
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
              onChange={(e) => onChange({ ...agreed, [k]: e.target.checked })}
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
            onChange={(e) => onChange(Object.fromEntries(kinds.map((k) => [k, e.target.checked])))}
          />
          모두 동의
        </label>
      )}
    </fieldset>
  );
}

export function allConsented(policies: Policies | null, agreed: Record<string, boolean>): boolean {
  const kinds = policies ? Object.keys(policies.policies) : [];
  return kinds.length > 0 && kinds.every((k) => agreed[k]);
}

export function consentBody(policies: Policies): Record<string, string> {
  return Object.fromEntries(Object.keys(policies.policies).map((k) => [k, policies.version]));
}
