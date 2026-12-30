"""로컬 개발용 테스트 계정 만들기 (#167). 로컬 회원 DB에서만 실행된다.

가입 API와 같은 행(users·user_profiles·현재 버전 동의)을 넣는다. 가입 API의 비밀번호 길이 규칙(10자 이상)은
건너뛴다(로그인은 길이를 보지 않음). 같은 이메일이 있으면 비밀번호만 바꾸고 활성으로 돌린다.

  PILLMATE_ENV=local python -m backend.dev_seed --email test@test.com --password test
"""
import argparse
import getpass
import os
import sys
from uuid import uuid4

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "postgres", "host.docker.internal"}


def check_local(host):
    if (host or "").strip().lower() not in LOCAL_HOSTS:
        raise SystemExit(f"APP_DB_HOST={host!r}는 로컬 주소가 아닙니다. 테스트 계정은 로컬 회원 DB에만 만듭니다.")


def seed(email, password):
    from backend.api.auth import POLICIES, POLICY_VERSION
    from backend.db import transaction
    from backend.services.auth import hasher
    password_hash = hasher.hash(password)
    with transaction() as cursor:
        cursor.execute("SELECT id FROM app.users WHERE email_normalized=lower(btrim(%s))", (email,))
        row = cursor.fetchone()
        if row:
            cursor.execute("UPDATE app.users SET password_hash=%s, status='active', updated_at=now() WHERE id=%s",
                           (password_hash, row["id"]))
            return str(row["id"]), False
        user_id = str(uuid4())
        cursor.execute("INSERT INTO app.users(id,email,email_normalized,password_hash) VALUES (%s,%s,lower(btrim(%s)),%s)",
                       (user_id, email, email, password_hash))
        cursor.execute("INSERT INTO app.user_profiles(user_id) VALUES (%s)", (user_id,))
        for kind in POLICIES:
            cursor.execute("""INSERT INTO app.user_consents(id,user_id,consent_type,policy_version,accepted_at)
                VALUES (%s,%s,%s,%s,now())""", (str(uuid4()), user_id, kind, POLICY_VERSION))
        return user_id, True


def main(argv=None):
    ap = argparse.ArgumentParser(description="로컬 테스트 계정 만들기")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", help="비우면 입력받음")
    args = ap.parse_args(argv)
    from agents.core.config import load_project_env
    load_project_env()
    check_local(os.getenv("APP_DB_HOST"))
    password = args.password or getpass.getpass("비밀번호: ")
    user_id, created = seed(args.email, password)
    print(f"{'만듦' if created else '비밀번호 바꿈'}: {args.email} ({user_id}) @ {os.getenv('APP_DB_HOST')}/{os.getenv('APP_DB_NAME')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
