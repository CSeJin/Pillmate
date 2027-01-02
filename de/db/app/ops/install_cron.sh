#!/usr/bin/env bash
# ============================================================
# install_cron.sh — 회원 DB 정기 작업 등록 (#195, README 7단계)
# ============================================================
# 사용 (EC2, 저장소의 de/db/app/ops 에서):
#   sudo BACKUP_BUCKET=<버킷> ./install_cron.sh           # 설치 + 한 번씩 실행해 확인
#   sudo BACKUP_BUCKET=<버킷> ./install_cron.sh --no-run  # 설치만
#   sudo ./install_cron.sh --remove                       # 등록 해제 (/opt/drug_app 파일은 남김)
#
# - 파일을 /opt/drug_app 에 복사하고 postgres 계정 crontab 에 표시 블록(# >>> drug_app … # <<< drug_app)을
#   넣는다. 다시 실행하면 블록만 바꾼다 (중복 등록 없음). 저장소 파일을 고친 뒤에도 다시 실행.
# - 서버 시간대를 보고 한국 03:30(백업)·03:50(cleanup)에 맞춘다 (UTC면 18:30·18:50).
# - cron 의 PATH 에는 snap 경로가 없어서 aws 위치를 찾아 PATH 에 넣는다.
# - 로그: /var/log/postgresql/drug_app_*.log (postgresql-common 의 logrotate 대상)
# ============================================================
set -euo pipefail
cd "$(dirname "$0")"

DEST=/opt/drug_app
PG_PORT="${PG_PORT:-5433}"
LOGDIR=/var/log/postgresql
BEGIN_MARK="# >>> drug_app (#195) — de/db/app/ops/install_cron.sh 가 관리"
END_MARK="# <<< drug_app"
MODE=install; RUN=1
for a in "$@"; do
    case "$a" in
        --no-run) RUN=0 ;;
        --remove) MODE=remove ;;
        -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
        *) echo "알 수 없는 옵션: $a" >&2; exit 2 ;;
    esac
done
die() { echo "❌ $*" >&2; exit 1; }
[[ $EUID -eq 0 ]] || die "sudo 로 실행하세요"
id postgres >/dev/null 2>&1 || die "postgres 계정 없음"

current="$(crontab -u postgres -l 2>/dev/null || true)"
strip() { awk -v b="$BEGIN_MARK" -v e="$END_MARK" '$0==b{skip=1;next} $0==e{skip=0;next} !skip'; }
others="$(strip <<<"$current")"

if [[ $MODE == remove ]]; then
    printf '%s\n' "$others" | sed '/^$/N;/^\n$/D' | crontab -u postgres -
    echo "✅ drug_app 블록 해제"; crontab -u postgres -l 2>/dev/null || true; exit 0
fi

: "${BACKUP_BUCKET:?BACKUP_BUCKET 필요 (예: sudo BACKUP_BUCKET=pillmate-backup ./install_cron.sh)}"

# 블록 밖에 손으로 넣은 옛 줄이 있으면 중복 실행된다
if grep -q "$DEST" <<<"$others"; then
    echo "$others" | grep -n "$DEST" >&2
    die "블록 밖에 $DEST 줄이 있습니다. sudo crontab -u postgres -e 로 지운 뒤 다시 실행"
fi

AWS="$(command -v aws || ls /snap/bin/aws /usr/local/bin/aws 2>/dev/null | head -1 || true)"
[[ -n "$AWS" ]] || die "aws CLI 없음 (sudo snap install aws-cli --classic)"
command -v psql >/dev/null || die "psql 없음"

case "$(date +%z)" in
    +0000) H_BACKUP=18; H_CLEAN=18 ;;
    +0900) H_BACKUP=3;  H_CLEAN=3 ;;
    *) die "서버 시간대 $(date +%Z)($(date +%z)) — UTC 또는 Asia/Seoul 에서만 시각을 자동으로 맞춥니다" ;;
esac

has_test_db="$(sudo -u postgres psql -X -p "$PG_PORT" -Atc "SELECT 1 FROM pg_database WHERE datname='drug_app_test'" || true)"

install -d -o postgres -g postgres -m 750 "$DEST"
install -o postgres -g postgres -m 700 backup.sh "$DEST/backup.sh"
install -o postgres -g postgres -m 640 cleanup.sql reclaim_leases.sql "$DEST/"
install -d -o postgres -g postgres -m 700 /var/backups/drug_app

PSQL="psql -X -p $PG_PORT -v ON_ERROR_STOP=1"
block="$BEGIN_MARK
PATH=/usr/local/bin:/usr/bin:/bin:$(dirname "$AWS")
# 회원 DB 백업 → S3 (한국 03:30)
30 $H_BACKUP * * * BACKUP_BUCKET=$BACKUP_BUCKET PGPORT=$PG_PORT $DEST/backup.sh >> $LOGDIR/drug_app_backup.log 2>&1
# 보관 기간 지난 세션·요청·카카오 가입 대기 삭제 (한국 03:50)
50 $H_CLEAN * * * $PSQL -d drug_app -f $DEST/cleanup.sql >> $LOGDIR/drug_app_cleanup.log 2>&1
# lease 만료 10분 지난 processing 요청 → failed (10분마다)
*/10 * * * * $PSQL -d drug_app -qAt -f $DEST/reclaim_leases.sql >> $LOGDIR/drug_app_reclaim.log 2>&1"
[[ -n "$has_test_db" ]] && block+="
*/10 * * * * $PSQL -d drug_app_test -qAt -f $DEST/reclaim_leases.sql >> $LOGDIR/drug_app_test_reclaim.log 2>&1"
block+="
$END_MARK"

{ [[ -n "$others" ]] && printf '%s\n\n' "$others"; printf '%s\n' "$block"; } | crontab -u postgres -
echo "✅ crontab (postgres) 등록"
crontab -u postgres -l | awk -v b="$BEGIN_MARK" -v e="$END_MARK" '$0==b{p=1} p; $0==e{p=0}'

(( RUN )) || exit 0
echo; echo "▶ 한 번씩 실행해 확인"
sudo -u postgres env PATH="/usr/local/bin:/usr/bin:/bin:$(dirname "$AWS")" \
    BACKUP_BUCKET="$BACKUP_BUCKET" PGPORT="$PG_PORT" "$DEST/backup.sh"
sudo -u postgres $PSQL -d drug_app -f "$DEST/cleanup.sql"
sudo -u postgres $PSQL -d drug_app -qAt -f "$DEST/reclaim_leases.sql"
echo; echo "▶ S3 확인"
sudo -u postgres "$AWS" s3 ls "s3://$BACKUP_BUCKET/backup/drug_app/" 2>&1 | tail -3 \
    || echo "(목록 권한이 없으면 콘솔에서 backup/drug_app/ 확인)"
systemctl is-active --quiet cron || echo "⚠️ cron 서비스가 꺼져 있습니다: sudo systemctl enable --now cron"
echo "✅ 완료. 내일 아침 확인: sudo tail -2 $LOGDIR/drug_app_backup.log"
