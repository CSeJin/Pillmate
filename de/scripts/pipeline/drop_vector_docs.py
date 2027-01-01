"""[PIPELINE] 벡터 테이블에서 ETL이 뺀 문서만 지우기 (#202, 재임베딩 없이)

etl_doctype_refine.py v3가 남긴 제외 목록(silver/refined/symptoms_excluded/<날짜>/health_portal_excluded.json)의
doc_id에 해당하는 조각(…_c0, _c1 …)을 drug_documents_v2에서 지운다. 다른 문서는 그대로다.

  - 로컬: PostgreSQL(PG_HOST 등, config/.env.local)에 바로 DELETE
  - EC2: publish_vector.py와 같은 SSH 접속으로 psql DELETE (검색 중단 없음, 한 트랜잭션)
  - S3 덤프(gold/pgvector_dump)는 바꾸지 않는다 → 그 덤프로 다시 복원하면 지운 문서가 돌아온다.
    다음 재임베딩부터는 silver/refined/symptoms에 없으므로 덤프에도 없다.

사용:
  PILLMATE_ENV=local python de/scripts/pipeline/drop_vector_docs.py --dry-run            # 로컬에서 지울 조각 수만
  PILLMATE_ENV=local python de/scripts/pipeline/drop_vector_docs.py                      # 로컬 삭제
  PILLMATE_ENV=local python de/scripts/pipeline/drop_vector_docs.py --target ec2 [--dry-run]
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TABLE = "drug_documents_v2"
EXCLUDED_PREFIX = "silver/refined/symptoms_excluded/"
EXCLUDED_FILE = "health_portal_excluded.json"
_KEY_RE = re.compile(r"^silver/refined/symptoms_excluded/(\d{4}-\d{2}-\d{2})/health_portal_excluded\.json$")
# 조각 doc_id = 문서 doc_id + (_caution) + _c<번호> (노트북 rows_* 와 같은 꼴)
BASE_ID_SQL = "regexp_replace(doc_id, '(_caution)?_c[0-9]+$', '')"


# ── 판단 로직 (DB·S3 없이 테스트) ─────────────────────────────

def pick_latest(keys: list[str]) -> str | None:
    dated = [(m.group(1), k) for k in keys if (m := _KEY_RE.match(k))]
    return max(dated)[1] if dated else None


def doc_ids(manifest: dict) -> list[str]:
    """제외 목록의 doc_id (빈 값·중복 제외, 순서 유지). 질환 문서(symptom)가 아닌 doc_id는 받지 않음"""
    seen, out = set(), []
    for it in manifest.get("items", []):
        d = str(it.get("doc_id", "")).strip()
        if d and d.startswith("portal_") and d not in seen:
            seen.add(d)
            out.append(d)
    return out


def literal_array(ids: list[str]) -> str:
    return "ARRAY[" + ",".join("'" + i.replace("'", "''") + "'" for i in ids) + "]::text[]"


def where_sql(ids: list[str]) -> str:
    return f"doc_type IN ('symptom_info', 'symptom_redflag') AND {BASE_ID_SQL} = ANY({literal_array(ids)})"


def count_sql(ids: list[str]) -> str:
    return f"SELECT doc_type, count(*) FROM {TABLE} WHERE {where_sql(ids)} GROUP BY doc_type ORDER BY doc_type"


def delete_sql(ids: list[str]) -> str:
    return f"BEGIN; DELETE FROM {TABLE} WHERE {where_sql(ids)}; ANALYZE {TABLE}; COMMIT;"


# ── 실행 ─────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["local", "ec2"], default="local")
    ap.add_argument("--manifest", default="", help="제외 목록 S3 키 (비우면 가장 최근 날짜)")
    ap.add_argument("--dry-run", action="store_true", help="지울 조각 수만 확인")
    args = ap.parse_args(argv)

    sys.path.insert(0, str(ROOT))
    from agents.core.config import load_project_env
    load_project_env()
    sys.path.insert(0, str(ROOT / "de" / "scripts"))
    from utils_s3 import download_json, list_keys   # S3_BUCKET을 import 때 읽으므로 환경 변수 뒤에

    key = args.manifest or pick_latest(list_keys(EXCLUDED_PREFIX))
    if not key:
        raise SystemExit(f"❌ 제외 목록이 없습니다 ({EXCLUDED_PREFIX}) → etl_doctype_refine.py --target symptoms 먼저")
    manifest = download_json(key)
    ids = doc_ids(manifest)
    print(f"제외 목록 {key}: {manifest.get('version', '-')} · 문서 {len(ids)}개")
    if not ids:
        return 0

    if args.target == "local":
        import psycopg2
        conn = psycopg2.connect(host=os.getenv("PG_HOST", "localhost"), port=int(os.getenv("PG_PORT", "5432")),
                                dbname=os.getenv("VECTOR_DB", "drug_rag"), user=os.getenv("PG_USER", "postgres"),
                                password=os.getenv("PG_PASSWORD", ""))
        conn.autocommit = True
        try:
            with conn.cursor() as cur:
                cur.execute(count_sql(ids))
                rows = cur.fetchall()
                print("지울 조각: " + (", ".join(f"{d} {n:,}" for d, n in rows) or "0"))
                if rows and not args.dry_run:
                    cur.execute(delete_sql(ids))
                    cur.execute(count_sql(ids))
                    print(f"삭제 뒤 남은 조각: {sum(n for _, n in cur.fetchall())}")
        finally:
            conn.close()
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            from publish_vector import Remote
        except ModuleNotFoundError as e:   # paramiko는 Airflow 이미지에만 있음
            raise SystemExit(f"❌ {e.name} 없음 → pip install paramiko (EC2 SSH 접속용)") from e
        r = Remote(os.getenv("EC2_HOST"), os.getenv("EC2_USER", "ubuntu"), os.getenv("EC2_SSH_KEY_PATH"))
        port = int(os.getenv("EC2_PG_PORT", "5433"))
        try:
            out = r.psql(port, count_sql(ids)).strip()
            print("지울 조각: " + (out.replace("\n", ", ") or "0"))
            if out and not args.dry_run:
                r.psql(port, delete_sql(ids))
                print(f"삭제 뒤 남은 조각: {r.psql(port, count_sql(ids)).strip() or '0'}")
        finally:
            r.close()
    if args.dry_run:
        print("(dry-run) 지우지 않음")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
