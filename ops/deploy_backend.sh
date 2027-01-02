#!/usr/bin/env bash
# ============================================================
# deploy_backend.sh — EC2 백엔드 배포 한 번에 (#195)
# ============================================================
# 사용 (EC2, ubuntu 계정, docker 그룹):
#   ops/deploy_backend.sh                # pull → 확인 → 교체 → 헬스 체크
#   ops/deploy_backend.sh --no-pull      # 지금 체크아웃된 커밋 그대로 (되돌리기용)
#   ops/deploy_backend.sh --check        # 자원·마이그레이션만 확인하고 끝 (변경 없음)
#   ops/deploy_backend.sh --skip-migrate-check
#
# 순서: 자원 확인 → git pull --ff-only → 마이그레이션 확인 → 디스크 예측
#       → 옛 컨테이너·이미지 삭제 → 빌드 → builder prune → run → 헬스 체크
# - EBS 25GB에 이미지 2.5GB + E5 2.3GB(볼륨)라 옛 이미지를 지운 뒤 빌드한다.
#   그래서 빌드하는 동안(수 분) 백엔드가 멈춘다. 멈추기 전에 가능한 검사는 모두 먼저 한다.
# - 마이그레이션은 적용하지 않고 확인만 한다. 미적용이 있으면 옛 컨테이너를 건드리기 전에 멈춘다.
#   확인은 같은 서버의 postgres 계정(peer 인증, sudo -n)으로 한다. 비밀번호가 필요 없다.
# - 실패하면 마지막 줄에 되돌리기 명령을 출력한다.
# ============================================================
set -euo pipefail
cd "$(dirname "$0")/.."

NAME=pillmate-backend
IMAGE=pillmate-backend
ENV_FILE=config/.env
VOLUME=pillmate-models
PORT=8000
PG_PORT="${PG_PORT:-5433}"
MIN_FREE_GB="${MIN_FREE_GB:-6}"      # 빌드 중 필요: 이미지 2.5GB + 중간층·pip 임시 파일
MIN_MEM_MB="${MIN_MEM_MB:-2600}"     # E5-large 약 2.3GB + 여유
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-180}"

PULL=1; CHECK_ONLY=0; MIGRATE_CHECK=1
for a in "$@"; do
    case "$a" in
        --no-pull) PULL=0 ;;
        --check) CHECK_ONLY=1 ;;
        --skip-migrate-check) MIGRATE_CHECK=0 ;;
        -h|--help) sed -n '2,19p' "$0"; exit 0 ;;
        *) echo "알 수 없는 옵션: $a" >&2; exit 2 ;;
    esac
done

T0=$SECONDS
log()  { printf '\n▶ %s\n' "$*"; }
warn() { printf '⚠️  %s\n' "$*" >&2; }
die()  { printf '❌ %s\n' "$*" >&2; [[ -n "${HINT:-}" ]] && printf '   → %s\n' "$HINT" >&2; exit 1; }

exec 9>/tmp/pillmate_deploy.lock
flock -n 9 || die "다른 배포가 실행 중입니다 (/tmp/pillmate_deploy.lock)"

[[ -f "$ENV_FILE" ]] || die "$ENV_FILE 없음"
command -v docker >/dev/null || die "docker 없음"

DOCKER_ROOT="$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || echo /var/lib/docker)"
free_gb() { df -Pk "$DOCKER_ROOT" 2>/dev/null | awk 'NR==2{printf "%.1f", $4/1048576}'; }
mem_avail_mb() { awk '/^MemAvailable:/{printf "%d", $2/1024}' /proc/meminfo; }

resources() {
    df -h / "$DOCKER_ROOT" 2>/dev/null | awk '!seen[$0]++'
    free -m
    docker system df 2>/dev/null || true
    docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}' 2>/dev/null || true
    last="$(sudo -n ls -1t /var/backups/drug_app 2>/dev/null | head -1 || true)"
    echo "최근 회원 DB 백업: ${last:-(없음 — de/db/app/ops/install_cron.sh 확인)}"
}

# ---------- 1. 자원 ----------
log "자원 (배포 전)"
resources

# ---------- 2. 코드 ----------
PREV="$(git rev-parse --short HEAD)"
if (( PULL )) && (( ! CHECK_ONLY )); then
    log "git pull"
    git diff --quiet && git diff --cached --quiet || die "추적 파일에 커밋 안 된 변경이 있습니다 (git status 확인)"
    git pull --ff-only
fi
NEW="$(git rev-parse --short HEAD)"
echo "커밋: $PREV → $NEW ($(git log -1 --format=%s | cut -c1-60))"

# ---------- 3. 마이그레이션 ----------
if (( MIGRATE_CHECK )); then
    log "회원 DB 마이그레이션 확인"
    DB="$(grep -E '^APP_DB_NAME=' "$ENV_FILE" | tail -1 | cut -d= -f2- | tr -d "\"'\r")"
    DB="${DB:-drug_app}"
    applied="$(sudo -n -u postgres psql -X -p "$PG_PORT" -d "$DB" -At -F '|' \
        -c "SELECT version, checksum FROM app.schema_migrations ORDER BY version" 2>/dev/null)" \
        || { HINT="sudo 권한·DB($DB, 포트 $PG_PORT) 확인. 확인 없이 진행: --skip-migrate-check"; die "마이그레이션 상태를 읽지 못했습니다"; }
    pending=(); changed=()
    for f in de/db/app/migrations/V[0-9][0-9][0-9]__*.sql; do
        ver="$(basename "$f" .sql)"; sum="$(sha256sum "$f" | cut -d' ' -f1)"
        rec="$(grep -E "^${ver}\|" <<<"$applied" || true)"
        if [[ -z "$rec" ]]; then pending+=("$ver")
        elif [[ "${rec#*|}" != "$sum" ]]; then changed+=("$ver"); fi
    done
    echo "DB $DB: 적용 $(grep -c . <<<"$applied" || true)건"
    (( ${#changed[@]} )) && { HINT="적용된 파일은 고치지 말고 새 V### 파일로"; die "적용 후 바뀐 파일: ${changed[*]}"; }
    if (( ${#pending[@]} )); then
        HINT="de/db/app/README.md 4단계로 ./migrate.sh 실행 후 다시 배포 (백엔드는 그대로 돌고 있음)"
        die "미적용 마이그레이션: ${pending[*]}"
    fi
    echo "✅ 미적용 없음"
fi

# ---------- 4. 디스크 예측 ----------
log "디스크 예측"
old_bytes="$(docker image inspect -f '{{.Size}}' "$IMAGE" 2>/dev/null || echo 0)"
short() {   # 옛 이미지를 지운 뒤 예상 여유가 기준보다 작으면 0
    now_gb="$(free_gb)"
    proj_gb="$(awk -v f="$now_gb" -v o="$old_bytes" 'BEGIN{printf "%.1f", f + o/1073741824}')"
    echo "여유 ${now_gb}GB + 옛 이미지 $(awk -v o="$old_bytes" 'BEGIN{printf "%.1f", o/1073741824}')GB ≈ ${proj_gb}GB (필요 ${MIN_FREE_GB}GB)"
    awk -v p="$proj_gb" -v m="$MIN_FREE_GB" 'BEGIN{exit !(p < m)}'
}
if short; then
    if (( CHECK_ONLY )); then
        warn "배포하면 빌드 캐시·dangling 이미지를 먼저 정리합니다"
    else
        echo "빌드 캐시·dangling 이미지 정리 (백엔드는 그대로)"
        docker builder prune -af >/dev/null; docker image prune -f >/dev/null
        if short; then
            HINT="docker system df · sudo journalctl --vacuum-size=200M · ls -lh /var/backups/drug_app · sudo du -xh / --max-depth=2 | sort -h | tail"
            die "옛 이미지를 지워도 디스크가 부족합니다 (백엔드는 그대로 돌고 있음)"
        fi
    fi
fi

if (( CHECK_ONLY )); then
    echo; echo "✅ 확인만 했습니다 (--check). 변경 없음"; exit 0
fi

# ---------- 5. 교체 ----------
ROLLBACK="git checkout $PREV && ops/deploy_backend.sh --no-pull   (끝나면 git checkout main)"
log "옛 컨테이너·이미지 삭제 (여기서부터 백엔드 멈춤)"
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker image rm "$IMAGE" >/dev/null 2>&1 || true
docker image prune -f >/dev/null

log "빌드"
HINT="$ROLLBACK"
# buildx가 있으면 BuildKit, 없으면 기존 빌더 (EC2 docker.io 패키지에는 buildx가 따로: sudo apt install docker-buildx)
if docker buildx version >/dev/null 2>&1; then BK=1; else BK=0; echo "(buildx 없음 → 기존 빌더)"; fi
DOCKER_BUILDKIT=$BK docker build -f docker/backend.Dockerfile -t "$IMAGE" \
    --label "pillmate.commit=$NEW" . || die "빌드 실패 (백엔드 멈춤 상태)"

log "빌드 캐시 정리"
docker builder prune -f 2>/dev/null | tail -1 || true
docker image prune -f >/dev/null
echo "여유 디스크 $(free_gb)GB"

mem="$(mem_avail_mb)"
(( mem < MIN_MEM_MB )) && warn "가용 메모리 ${mem}MB < ${MIN_MEM_MB}MB — 첫 검색에서 E5 로드 중 OOM 가능 (CHAT_MAX_WORKERS=1인지, 다른 프로세스 확인)"

log "실행"
docker run -d --name "$NAME" --restart unless-stopped \
    --env-file "$ENV_FILE" -p "$PORT:$PORT" -v "$VOLUME:/models" -e HF_HOME=/models "$IMAGE" >/dev/null

# ---------- 6. 헬스 체크 ----------
log "헬스 체크 (최대 ${HEALTH_TIMEOUT}s)"
status=""
for (( i = 0; i < HEALTH_TIMEOUT; i += 5 )); do
    status="$(docker inspect -f '{{.State.Status}}/{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$NAME" 2>/dev/null || echo gone)"
    case "$status" in
        running/healthy) break ;;
        exited/*|dead/*|gone) break ;;
    esac
    sleep 5
done
if [[ "$status" != "running/healthy" ]] || ! curl -fsS --max-time 5 "http://127.0.0.1:$PORT/" >/dev/null; then
    docker logs --tail 60 "$NAME" 2>&1 || true
    die "헬스 체크 실패 (상태: $status)"
fi
logs="$(docker logs "$NAME" 2>&1 || true)"
grep -q "LLM 사용 가능" <<<"$logs" \
    && echo "✅ LLM 사용 가능" || warn "로그에 'LLM 사용 가능'이 없습니다 — docker logs $NAME 확인 (OPENAI 키)"

# 빌드가 PostgreSQL·임베딩 메모리를 스왑으로 밀어낸다 (#195 86MB, #196 약 1GB) → 여유가 있으면 되돌린다
swap_used="$(free -m | awk '/^Swap:/{print $3}')"
if (( swap_used > 200 )); then
    avail="$(mem_avail_mb)"
    if (( avail > swap_used + 500 )) && sudo -n true 2>/dev/null; then
        log "스왑 회수 (${swap_used}MB, 가용 ${avail}MB)"
        sudo -n swapoff -a && sudo -n swapon -a && echo "스왑 $(free -m | awk '/^Swap:/{print $3}')MB"
    else
        warn "스왑 ${swap_used}MB — 가용 메모리가 부족하거나 sudo가 비밀번호를 물어 회수하지 않음"
    fi
fi

log "자원 (배포 후)"
resources
echo
echo "✅ 배포 완료 $NEW · $(( SECONDS - T0 ))s"
