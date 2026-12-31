-- 카카오 로그인 (#182).
-- 카카오 전용 계정은 이메일·비밀번호가 없다 → users.email·email_normalized·password_hash NULL 허용.
-- 비밀번호가 없는 계정은 이메일 로그인이 되지 않는다(verify_password가 더미 해시와 비교해 실패).
-- 카카오 토큰은 저장하지 않는다. 회원번호(provider_user_id)와 닉네임만.
ALTER TABLE app.users
    ALTER COLUMN email DROP NOT NULL,
    ALTER COLUMN email_normalized DROP NOT NULL,
    ALTER COLUMN password_hash DROP NOT NULL,
    ADD COLUMN display_name varchar(100),
    ADD CONSTRAINT users_email_pair CHECK ((email IS NULL) = (email_normalized IS NULL));

-- ── user_identities: 외부 로그인 연결 (지금은 kakao만) ──
CREATE TABLE app.user_identities (
    id               uuid         NOT NULL DEFAULT gen_random_uuid(),
    provider         varchar(20)  NOT NULL,
    provider_user_id varchar(64)  NOT NULL,
    user_id          uuid         NOT NULL,
    created_at       timestamptz  NOT NULL DEFAULT now(),
    CONSTRAINT user_identities_pkey PRIMARY KEY (id),
    CONSTRAINT user_identities_user_fk FOREIGN KEY (user_id) REFERENCES app.users (id) ON DELETE CASCADE,
    CONSTRAINT user_identities_provider_key UNIQUE (provider, provider_user_id),
    CONSTRAINT user_identities_user_provider_key UNIQUE (user_id, provider),
    CONSTRAINT user_identities_provider_check CHECK (provider IN ('kakao')),
    CONSTRAINT user_identities_provider_user_id_not_blank CHECK (btrim(provider_user_id) <> '')
);

-- ── oauth_pending: 처음 카카오로 들어온 사람이 동의하기 전까지 (10분) ──
-- 쿠키에는 임의 토큰, DB에는 그 해시. 동의하면 계정을 만들고 이 행을 지운다.
CREATE TABLE app.oauth_pending (
    token_hash       char(64)     NOT NULL,
    provider         varchar(20)  NOT NULL,
    provider_user_id varchar(64)  NOT NULL,
    display_name     varchar(100),
    expires_at       timestamptz  NOT NULL,
    created_at       timestamptz  NOT NULL DEFAULT now(),
    CONSTRAINT oauth_pending_pkey PRIMARY KEY (token_hash),
    CONSTRAINT oauth_pending_token_hash_hex CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT oauth_pending_provider_check CHECK (provider IN ('kakao'))
);

GRANT SELECT, INSERT, UPDATE, DELETE ON app.user_identities TO :"runtime_role";
GRANT SELECT, INSERT, DELETE ON app.oauth_pending TO :"runtime_role";
