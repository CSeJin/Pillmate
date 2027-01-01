"""
[EVAL] 벡터 DB 기준일 비교: 이전 공개본 vs 새 덤프 (#190)

같은 테이블(drug_documents_v2)을 DB 두 개에서 비교합니다. 새 덤프를 다른 DB에 복원해 두고 실행합니다.
  - 문서 종류·구역(doc_type/section)별 청크 수, 원문서(item_seq) 수
  - compare_v1_v2.py의 질문 세트(v2 문서 종류)로 상위 결과 비교: 관련 비율, 1순위가 바뀐 질문

위치: de/scripts/eval/compare_vector_dates.py
실행 (저장소 루트, 호스트 venv):
  PILLMATE_ENV=local python de/scripts/eval/compare_vector_dates.py --base-db drug_rag --new-db drug_rag_new
  --top-k 10 / --exact (인덱스 끄고 전수 검색)

결과:
  de/eval_results/compare_dates_YYYYMMDD_HHMM.md
"""
from __future__ import annotations

import argparse
import os
import re
import statistics
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DE_DIR = ROOT / "de"
TABLE = "drug_documents_v2"
_DUMP_DATE = re.compile(r"pgvector_dump/(\d{4}-\d{2}-\d{2})/")


# ── 판단 로직 (DB 없이 테스트) ─────────────────────────────

def dump_label(db: str, comment: str | None) -> str:
    """'drug_rag (2026-10-22)' — 테이블 주석 'restored from gold/pgvector_dump/<날짜>/…'의 날짜."""
    m = _DUMP_DATE.search(comment or "")
    return f"{db} ({m.group(1)})" if m else db


def count_rows(base: dict, new: dict) -> list[tuple]:
    """(키, 이전, 새, 차이, 비율) — 두 쪽 키의 합집합, 키 순서대로."""
    out = []
    for key in sorted(set(base) | set(new)):
        b, n = base.get(key, 0), new.get(key, 0)
        out.append((key, b, n, n - b, (n - b) / b if b else None))
    return out


def top1_changed(base_rows: list, new_rows: list) -> bool:
    """1순위 이름이 바뀌었는지 (한쪽만 결과가 있으면 바뀜)."""
    name = lambda rows: (rows[0][0] or "").strip() if rows else None   # noqa: E731
    return name(base_rows) != name(new_rows)


def pct(v):
    return "-" if v is None else f"{v:+.1%}"


# ── DB ─────────────────────────────────────────────────────

def connect(db: str):
    import psycopg2
    return psycopg2.connect(host=os.getenv("PG_HOST", "localhost"), port=int(os.getenv("PG_PORT", "5432")),
                            dbname=db, user=os.getenv("PG_USER", "airflow"), password=os.getenv("PG_PASSWORD", "airflow"))


def table_info(conn) -> tuple[str | None, dict, dict]:
    """(테이블 주석, {(doc_type, section): 청크 수}, {doc_type: 원문서 수})"""
    with conn.cursor() as cur:
        cur.execute("SELECT obj_description(to_regclass(%s), 'pg_class')", (f"public.{TABLE}",))
        comment = cur.fetchone()[0]
        cur.execute(f"SELECT doc_type, COALESCE(NULLIF(section, ''), '-'), count(*) FROM {TABLE} GROUP BY 1, 2")
        chunks = {(d, s): n for d, s, n in cur.fetchall()}
        cur.execute(f"SELECT doc_type, count(DISTINCT NULLIF(item_seq, '')) FROM {TABLE} GROUP BY 1")
        items = {d: n for d, n in cur.fetchall()}
    conn.commit()
    return comment, chunks, items


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="벡터 DB 이전 공개본 vs 새 덤프 비교")
    ap.add_argument("--base-db", default="drug_rag", help="이전 공개본이 있는 DB")
    ap.add_argument("--new-db", default="drug_rag_new", help="새 덤프를 복원한 DB")
    ap.add_argument("--top-k", type=int, default=5)
    ap.add_argument("--exact", action="store_true", help="인덱스를 끄고 전수 검색")
    args = ap.parse_args(argv)

    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from agents.core.config import load_project_env
    load_project_env()
    env = dict(os.environ)
    import compare_v1_v2 as C   # 질문 세트·검색·요약 함수
    os.environ.clear()
    os.environ.update(env)      # compare_v1_v2가 config/.env를 override로 읽어 .env.local(로컬 DB) 값을 덮은 것을 되돌림

    model = None
    sides = {}
    for key, db in (("base", args.base_db), ("new", args.new_db)):
        conn = connect(db)
        ver, tables = C.setup_session(conn, args.exact)
        if C.V2_TABLE not in tables:
            raise SystemExit(f"❌ {db}에 {TABLE}이 없습니다")
        comment, chunks, items = table_info(conn)
        sides[key] = dict(db=db, conn=conn, label=dump_label(db, comment), chunks=chunks, items=items,
                          types={d for d, _ in chunks}, pgvector=ver)
    base, new = sides["base"], sides["new"]
    print(f"이전 {base['label']} / 새 {new['label']}")

    from sentence_transformers import SentenceTransformer
    print(f"모델 로드 중: {C.MODEL_NAME} (CPU)")
    model = SentenceTransformer(C.MODEL_NAME, device="cpu")
    warm = model.encode("query: 워밍업", normalize_embeddings=True)
    for s in sides.values():
        C.search(s["conn"], TABLE, warm, "drug_efficacy", None, 1)

    results = []
    for q in C.QUERIES:
        spec = q["v2"]
        if spec is None:
            continue
        qvec = model.encode(f"query: {q['q']}", normalize_embeddings=True)
        e = dict(q=q, spec=spec)
        for key, s in sides.items():
            e[key] = C.search(s["conn"], TABLE, qvec, spec[0], spec[1], args.top_k)[0] if spec[0] in s["types"] else []
        results.append(e)
    for s in sides.values():
        s["conn"].close()

    # ── 보고서 ──
    out_dir = DE_DIR / "eval_results"
    out_dir.mkdir(exist_ok=True)
    md = out_dir / f"compare_dates_{datetime.now():%Y%m%d_%H%M}.md"
    L = [f"# 벡터 DB 기준일 비교 ({datetime.now():%Y-%m-%d %H:%M})", "",
         f"- 이전 **{base['label']}** / 새 **{new['label']}** / 테이블 `{TABLE}` / 모델 `{C.MODEL_NAME}`",
         f"- top-{args.top_k} / {'전수 검색' if args.exact else '인덱스 사용'} / pgvector {base['pgvector']} · {new['pgvector']}", "",
         "## 청크 수 (doc_type / section)", "", "| 문서 | 이전 | 새 | 차이 | 비율 |", "|---|---:|---:|---:|---:|"]
    rows = count_rows(base["chunks"], new["chunks"])
    L += [f"| {d}/{s} | {b:,} | {n:,} | {diff:+,} | {pct(r)} |" for (d, s), b, n, diff, r in rows]
    tb, tn = sum(base["chunks"].values()), sum(new["chunks"].values())
    L += [f"| **합계** | {tb:,} | {tn:,} | {tn - tb:+,} | {pct((tn - tb) / tb if tb else None)} |", "",
          "## 원문서 수 (item_seq)", "", "| doc_type | 이전 | 새 | 차이 |", "|---|---:|---:|---:|"]
    L += [f"| {d} | {b:,} | {n:,} | {diff:+,} |" for d, b, n, diff, _ in count_rows(base["items"], new["items"]) if b or n]
    L += ["", "## 검색 (compare_v1_v2 질문 세트, v2 문서 종류)", "",
          "| ID | 질문 | 문서 | 관련 이전 | 관련 새 | 1순위 이전 | 1순위 새 |", "|---|---|---|---:|---:|---|---|"]
    hits = {"base": [], "new": []}
    changed = 0
    for e in results:
        q, sm = e["q"], {k: C.summarize(e[k], e["q"]["keywords"]) for k in ("base", "new")}
        for k in hits:
            if sm[k]["hit"] is not None:
                hits[k].append(sm[k]["hit"])
        ch = top1_changed(e["base"], e["new"])
        changed += ch
        top = {k: (e[k][0][0] or "-") if e[k] else "-" for k in ("base", "new")}
        L.append(f"| {q['id']} | {q['q']} | {'/'.join(x for x in e['spec'] if x)} | {C.fmt(sm['base']['hit'], True)} | "
                 f"{C.fmt(sm['new']['hit'], True)} | {top['base']} | {'**' + top['new'] + '**' if ch else top['new']} |")
    avg = {k: (f"{statistics.mean(v):.0%}" if v else "-") for k, v in hits.items()}
    L += ["", f"**평균 관련 비율: 이전 {avg['base']} / 새 {avg['new']} · 1순위 바뀐 질문 {changed}/{len(results)}**", ""]
    for e in results:
        if not top1_changed(e["base"], e["new"]):
            continue
        L += [f"### {e['q']['id']} · {e['q']['q']}", ""]
        for k, name in (("base", "이전"), ("new", "새")):
            L.append(f"**{name}**")
            L += [f"{i}. [{r[3]:.3f}] {r[0] or '(이름 없음)'} — {C.clip(r[2])}" for i, r in enumerate(e[k], 1)] or ["- (없음)"]
            L.append("")
    md.write_text("\n".join(L), encoding="utf-8")
    print(f"청크 합계 {tb:,} → {tn:,} ({tn - tb:+,}) / 관련 이전 {avg['base']} · 새 {avg['new']} / 1순위 바뀜 {changed}/{len(results)}")
    print(f"보고서: {md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
