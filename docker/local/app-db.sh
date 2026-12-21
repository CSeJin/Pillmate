#!/usr/bin/env bash
# 로컬 회원 DB(drug_app): 계정·DB 생성(bootstrap) → migration
# 운영과 같은 de/db/app 파일을 그대로 쓰고, 로컬이라 SSL만 끔. 다시 실행해도 안전.
set -euo pipefail
cd "${APP_DB_DIR:-/work/de/db/app}"

export PGHOST="${PG_HOST:-postgres}" PGPORT="${PG_PORT:-5432}" PGUSER="${PG_USER:-postgres}" PGPASSWORD="${PG_PASSWORD:?}"
export PGSSLMODE=disable

echo "[1] bootstrap: ${APP_DB_NAME} / app_migrator / ${APP_DB_USER}"
psql -X -q -v ON_ERROR_STOP=1 -d postgres \
  -v db="${APP_DB_NAME}" -v migrator=app_migrator -v runtime="${APP_DB_USER}" -v runtime_limit=8 \
  -v migrator_pw="${APP_DB_MIGRATOR_PASSWORD:?}" -v runtime_pw="${APP_DB_PASSWORD:?}" \
  -f 00_bootstrap.sql > /dev/null

echo "[2] migration"
APP_DB_HOST="$PGHOST" APP_DB_PORT="$PGPORT" APP_DB_SSLMODE=disable \
APP_DB_MIGRATOR_USER=app_migrator APP_DB_RUNTIME_USER="${APP_DB_USER}" \
  bash ./migrate.sh
