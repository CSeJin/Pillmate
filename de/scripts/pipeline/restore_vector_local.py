"""
[PIPELINE] 로컬 벡터 DB 복원: S3 gold 덤프 → 로컬 PostgreSQL 15 + pgvector
=====
publish_vector.py(EC2 교체)의 로컬판입니다. 로컬 재현 환경(`make restore`)에서 씁니다.

  1. 덤프 고르기: --dump-key, 없으면 gold/pgvector_dump/ 아래 가장 최근 날짜 폴더의 덤프
  2. 받기: --cache-dir에 같은 크기 파일이 있으면 다시 받지 않음
  3. 덤프 안에 drug_documents_v2가 있는지 확인 (pg_restore -l)
  4. drug_rag DB · vector 확장 준비 (없으면 생성, pgvector 0.5 미만이면 중단)
  5. 이미 같은 덤프가 복원돼 있으면 건너뜀 (--force로 다시 복원)
  6. 기존 테이블 삭제 → pg_restore → ANALYZE → 테이블 주석에 덤프 키 기록
  7. doc_type별 건수 확인 (publish_vector.py와 같은 기준)

안전장치: 로컬 주소(localhost, 127.0.0.1, compose 서비스 이름 postgres)가 아니면 실행하지 않습니다.
config/.env의 PG_*가 EC2를 가리키는 상태로 잘못 실행해도 공용 서버 테이블을 지우지 않습니다.

필요한 환경변수
  PG_HOST / PG_PORT / PG_USER / PG_PASSWORD   로컬 PostgreSQL 관리자 계정 (compose에서 지정)
  VECTOR_DB (기본 drug_rag)
  AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / S3_BUCKET   (--dump-file을 주면 필요 없음)

사용:
  python pipeline/restore_vector_local.py                 # 최신 덤프
  python pipeline/restore_vector_local.py --dry-run       # 고른 덤프·접속만 확인
  python pipeline/restore_vector_local.py --dump-key gold/pgvector_dump/YYYY-MM-DD/파일이름.dump --force
  python pipeline/restore_vector_local.py --dump-file /cache/drug_rag_v3.dump
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

TABLE = "drug_documents_v2"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vector_tools import PERMIT_OTC_INDEX_SQL  # noqa: E402  (검색과 같은 조건의 부분 인덱스)
ARCHIVE_TABLE = "dur_interaction_archive"
DUMP_PREFIX = "gold/pgvector_dump/"
DOC_TYPES = {"drug_caution", "drug_efficacy", "drug_permit", "drug_side_effect", "drug_usage",
             "dur_ingredient", "symptom_info", "symptom_redflag"}
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "postgres", "host.docker.internal"}
MIN_PGVECTOR = (0, 5, 0)          # HNSW 인덱스 지원
COMMENT_PREFIX = "restored from "

_DUMP_KEY_RE = re.compile(r"^gold/pgvector_dump/(\d{4}-\d{2}-\d{2})/[^/]+\.dump$")


# ── 판단 로직 (DB·S3 없이 테스트 가능) ─────────────────────────

def pick_latest_dump(keys: list[str]) -> str | None:
    """gold/pgvector_dump/YYYY-MM-DD/*.dump 중 날짜가 가장 최근인 것. 같은 날이면 이름순 마지막."""
    dated = [(m.group(1), k) for k in keys if (m := _DUMP_KEY_RE.match(k))]
    return max(dated)[1] if dated else None


def check_local_target(host: str | None) -> None:
    """로컬 주소가 아니면 중단 (공용 서버 보호)."""
    if (host or "").strip().lower() not in LOCAL_HOSTS:
        raise SystemExit(f"PG_HOST={host!r} 는 로컬 주소가 아닙니다. 이 스크립트는 로컬 DB에만 씁니다 "
                         f"(허용: {', '.join(sorted(LOCAL_HOSTS))}). 공용 서버 교체는 publish_vector.py를 쓰세요.")


def parse_version(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", text)[:3])


def toc_tables(toc: str) -> set[str]:
    """pg_restore -l 출력에서 TABLE 항목 이름."""
    tables = set()
    for line in toc.splitlines():
        if line.startswith(";"):
            continue
        m = re.search(r"\bTABLE (?:public|\S+) (\S+)\b", line)
        if m and " TABLE DATA " not in line:
            tables.add(m.group(1))
    return tables


def check_client_matches_server(client_version: str, server_version_num: int) -> None:
    """pg_restore 메이저 버전이 서버와 다르면 중단.
    새 클라이언트는 옛 서버가 모르는 설정을 보냄 (예: 17의 SET transaction_timeout → 15 서버 오류)."""
    client_major = parse_version(client_version)[0]
    server_major = server_version_num // 10000
    if client_major != server_major:
        raise SystemExit(f"pg_restore {client_major} ≠ 서버 PostgreSQL {server_major}. "
                         f"같은 메이저 버전의 클라이언트로 실행하세요 (tools 이미지: docker compose build tools).")


def already_restored(comment: str | None, dump_key: str) -> bool:
    return (comment or "") == COMMENT_PREFIX + dump_key


def verify_counts(counts: dict[str, int], min_total: int, expected_total: int = 0) -> list[str]:
    """복원 결과 문제 목록 (비어 있으면 통과). publish_vector.py와 같은 기준."""
    problems = []
    if missing := DOC_TYPES - counts.keys():
        problems.append(f"doc_type 누락: {sorted(missing)}")
    total = sum(counts.values())
    if total < min_total:
        problems.append(f"전체 {total:,} < 최소 {min_total:,}")
    if expected_total and total != expected_total:
        problems.append(f"전체 {total:,} ≠ 기대 {expected_total:,}")
    return problems


# ── 실행 ──────────────────────────────────────────────────────

def log(msg: str) -> None:
    print(msg, flush=True)


def pg_env() -> dict:
    env = dict(os.environ)
    env["PGHOST"] = os.getenv("PG_HOST", "localhost")
    env["PGPORT"] = os.getenv("PG_PORT", "5432")
    env["PGUSER"] = os.getenv("PG_USER", "postgres")
    env["PGPASSWORD"] = os.getenv("PG_PASSWORD", "")
    return env


@contextmanager
def connect(dbname: str):
    """autocommit 연결 (CREATE DATABASE는 트랜잭션 밖에서만 됨). 끝나면 닫음.
    psycopg2의 `with conn:`은 autocommit이어도 트랜잭션을 열기 때문에 쓰지 않음."""
    import psycopg2
    conn = psycopg2.connect(host=os.getenv("PG_HOST", "localhost"), port=int(os.getenv("PG_PORT", "5432")),
                            user=os.getenv("PG_USER", "postgres"), password=os.getenv("PG_PASSWORD", ""),
                            dbname=dbname, connect_timeout=int(os.getenv("PG_CONNECT_TIMEOUT", "8")))
    conn.autocommit = True
    try:
        yield conn
    finally:
        conn.close()


def ensure_database(db: str) -> str:
    """DB·확장 준비 후 pgvector 버전 반환."""
    client = subprocess.run(["pg_restore", "--version"], check=True, capture_output=True, text=True).stdout
    with connect("postgres") as c, c.cursor() as cur:
        cur.execute("SHOW server_version_num")
        check_client_matches_server(client, int(cur.fetchone()[0]))
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db,))
        if not cur.fetchone():
            log(f"  DB 생성: {db}")
            cur.execute(f'CREATE DATABASE "{db}"')
    with connect(db) as c, c.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
        cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        version = cur.fetchone()[0]
    if parse_version(version) < MIN_PGVECTOR:
        raise SystemExit(f"pgvector {version} < 0.5.0 → HNSW 인덱스를 쓸 수 없습니다. 이미지(pgvector/pgvector:pg15)를 갱신하세요.")
    return version


def table_comment(db: str) -> str | None:
    with connect(db) as c, c.cursor() as cur:
        cur.execute("SELECT obj_description(to_regclass(%s), 'pg_class')", (f"public.{TABLE}",))
        row = cur.fetchone()
        return row[0] if row else None


def download(dump_key: str, cache_dir: Path) -> Path:
    from utils_s3 import BUCKET, get_s3_client
    if not BUCKET:
        raise SystemExit("S3_BUCKET이 없습니다 (config/.env). 덤프 파일이 이미 있으면 --dump-file로 지정하세요.")
    s3 = get_s3_client()
    size = s3.head_object(Bucket=BUCKET, Key=dump_key)["ContentLength"]
    path = cache_dir / Path(dump_key).name
    if path.exists() and path.stat().st_size == size:
        log(f"  캐시 사용: {path} ({size / 1e6:,.0f} MB)")
        return path
    cache_dir.mkdir(parents=True, exist_ok=True)
    log(f"  다운로드: s3://{BUCKET}/{dump_key} ({size / 1e6:,.0f} MB)")
    tmp = path.with_suffix(".part")
    s3.download_file(BUCKET, dump_key, str(tmp))
    tmp.replace(path)
    return path


def resolve_dump_key(dump_key: str | None, keys: list[str] | None = None) -> str:
    """dump_key가 비어 있으면 S3 최신 덤프 (publish_vector.py·drug_rag_publish DAG가 함께 씀, #166)."""
    if (dump_key or "").strip():
        return dump_key.strip()
    if keys is not None:
        key = pick_latest_dump(keys)
        if not key:
            raise SystemExit(f"S3에 덤프가 없습니다: {DUMP_PREFIX}YYYY-MM-DD/*.dump")
        return key
    return latest_dump_key()


def latest_dump_key() -> str:
    from utils_s3 import list_keys
    key = pick_latest_dump(list_keys(DUMP_PREFIX))
    if not key:
        raise SystemExit(f"S3에 덤프가 없습니다: {DUMP_PREFIX}YYYY-MM-DD/*.dump")
    return key


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="S3 gold 덤프 → 로컬 pgvector 복원")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--dump-key", help="예: gold/pgvector_dump/YYYY-MM-DD/파일이름.dump (기본: 최신)")
    src.add_argument("--dump-file", type=Path, help="이미 받은 덤프 파일 (S3 접속 안 함)")
    ap.add_argument("--cache-dir", type=Path, default=Path(os.getenv("DUMP_CACHE_DIR", ".cache/dumps")))
    ap.add_argument("--min-total", type=int, default=200_000)
    ap.add_argument("--expected-total", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=int(os.getenv("RESTORE_JOBS", "2")), help="pg_restore 병렬 수")
    ap.add_argument("--maintenance-work-mem", default=os.getenv("RESTORE_MAINTENANCE_WORK_MEM", "512MB"),
                    help="인덱스 생성 메모리 (복원 세션에만 적용)")
    ap.add_argument("--force", action="store_true", help="같은 덤프가 이미 복원돼 있어도 다시 복원")
    ap.add_argument("--dry-run", action="store_true", help="덤프 선택·접속·DB 준비까지만")
    args = ap.parse_args(argv)

    check_local_target(os.getenv("PG_HOST", "localhost"))
    db = os.getenv("VECTOR_DB", "drug_rag")
    t0 = time.time()

    log("[1] 덤프 선택")
    dump_key = args.dump_key or (f"file:{args.dump_file.name}" if args.dump_file else latest_dump_key())
    log(f"  {dump_key}")

    log("[2] DB 준비")
    log(f"  {os.getenv('PG_HOST', 'localhost')}:{os.getenv('PG_PORT', '5432')}/{db}, pgvector {ensure_database(db)}")
    if already_restored(table_comment(db), dump_key) and not args.force:
        log(f"  이미 복원됨 → 건너뜀 (다시 하려면 --force)")
        return 0
    if args.dry_run:
        log("  --dry-run: 여기서 멈춤")
        return 0

    log("[3] 덤프 받기")
    path = args.dump_file or download(dump_key, args.cache_dir)
    tables = toc_tables(subprocess.run(["pg_restore", "-l", str(path)], check=True,
                                       capture_output=True, text=True).stdout)
    if TABLE not in tables:
        raise SystemExit(f"덤프에 {TABLE}이 없습니다 (있는 테이블: {sorted(tables)})")

    log("[4] 복원 (기존 테이블 교체)")
    with connect(db) as c, c.cursor() as cur:
        cur.execute(f"DROP TABLE IF EXISTS {', '.join(t for t in (TABLE, ARCHIVE_TABLE) if t in tables)}")
    env = pg_env()
    # HNSW 인덱스 생성 메모리. 기본 64MB면 매우 느림. 서버 공유 메모리(shm)가 이 값 × --jobs 보다 커야 함
    env["PGOPTIONS"] = f"-c maintenance_work_mem={args.maintenance_work_mem}"
    result = subprocess.run(["pg_restore", "-d", db, "--no-owner", "--no-privileges",
                             "--jobs", str(args.jobs), str(path)], env=env)
    if result.returncode != 0:
        raise SystemExit("pg_restore 오류 (위 메시지 참고). 'shared memory ... No space left on device'면 "
                         "postgres의 shm_size를 늘리거나 --jobs·--maintenance-work-mem을 줄이세요. "
                         "확인 전이라 '복원됨'으로 기록하지 않았으니 다시 실행하면 처음부터 복원합니다.")
    with connect(db) as c, c.cursor() as cur:
        # 덤프에 없는 검색용 부분 인덱스 (#90, vector_tools.PERMIT_OTC_INDEX_SQL)
        cur.execute(f"SET maintenance_work_mem = '{args.maintenance_work_mem}'")
        cur.execute(PERMIT_OTC_INDEX_SQL)
        cur.execute(f"ANALYZE {TABLE}")
        cur.execute(f"SELECT doc_type, count(*) FROM {TABLE} GROUP BY 1 ORDER BY 1")
        counts = {k: int(v) for k, v in cur.fetchall()}

    log("[5] 확인")
    for k, v in counts.items():
        log(f"    {k:18} {v:>9,}")
    log(f"    {'합계':18} {sum(counts.values()):>9,}")
    if problems := verify_counts(counts, args.min_total, args.expected_total):
        raise SystemExit("복원 후 확인 실패: " + " / ".join(problems))
    with connect(db) as c, c.cursor() as cur:   # 확인을 통과한 덤프만 '복원됨'으로 기록
        cur.execute(f"COMMENT ON TABLE {TABLE} IS %s", (COMMENT_PREFIX + dump_key,))
    log(f"완료 ({(time.time() - t0) / 60:.1f}분)")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # de/scripts (utils_s3)
    sys.exit(main())
