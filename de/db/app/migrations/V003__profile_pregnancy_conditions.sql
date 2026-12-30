-- 건강 프로필에 임신 여부와 기저질환 (#171).
-- 상담을 시작할 때 엔진의 conditions에 넣는다: 임신이면 '임신 중'(임부 금기 #162), 기저질환은 이름 그대로
-- (판정 규칙 data/safety_rules.json의 conditions 규칙: 간 질환·소화성 궤양).
ALTER TABLE app.user_profiles
    ADD COLUMN pregnancy_status varchar(10) NOT NULL DEFAULT 'unknown',
    ADD COLUMN condition_status varchar(10) NOT NULL DEFAULT 'unknown',
    ADD CONSTRAINT user_profiles_pregnancy_status_check CHECK (pregnancy_status IN ('unknown', 'no', 'yes')),
    ADD CONSTRAINT user_profiles_condition_status_check CHECK (condition_status IN ('unknown', 'none', 'known'));

-- ── user_conditions: 기저질환 목록 (user_allergies와 같은 모양) ──
CREATE TABLE app.user_conditions (
    id              uuid         NOT NULL DEFAULT gen_random_uuid(),
    user_id         uuid         NOT NULL,
    name            varchar(200) NOT NULL,
    name_normalized varchar(200) NOT NULL,
    created_at      timestamptz  NOT NULL DEFAULT now(),
    CONSTRAINT user_conditions_pkey PRIMARY KEY (id),
    CONSTRAINT user_conditions_user_fk FOREIGN KEY (user_id) REFERENCES app.users (id) ON DELETE CASCADE,
    CONSTRAINT user_conditions_user_name_key UNIQUE (user_id, name_normalized),
    CONSTRAINT user_conditions_name_not_blank CHECK (btrim(name) <> ''),
    CONSTRAINT user_conditions_name_normalized_not_blank CHECK (btrim(name_normalized) <> '')
);

GRANT SELECT, INSERT, UPDATE, DELETE ON app.user_conditions TO :"runtime_role";
