"""벡터 검색 SQL이 어디서 느린지 (#90): search_drugs가 쓰는 질의를 EXPLAIN ANALYZE로 3번씩 잰다.

실행: python de/scripts/checks/diag_vector_speed.py [--partial-index]   ← EC2 DB(config/.env). PILLMATE_ENV=local이면 로컬 Docker DB를 잰다
      결과: docs/vector_speed.md
  --partial-index : 허가정보 요약·일반의약품·허가 유효만 담은 HNSW 부분 인덱스를 만든다 (없을 때만, 되돌리기: DROP INDEX)

처음 보는 질문 10개로 효능·허가정보 검색을 각각 재서, 따뜻한 반복(같은 질문)과 차이를 본다.
차이가 크면 DB 캐시(shared_buffers·OS 캐시)에 인덱스가 다 올라가지 않는 것이다.
"""
from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "de" / "scripts"))
OUT_PATH = ROOT / "docs" / "vector_speed.md"
QUERY = "머리가 아프고 열이 나요"
NEW_QUERIES = ["무릎이 시큰거려요", "콧물이 줄줄 흘러요", "속이 더부룩하고 체한 것 같아요", "눈이 가렵고 충혈됐어요",
               "입술에 물집이 생겼어요", "발뒤꿈치가 갈라졌어요", "벌레 물린 데가 부었어요", "생리통이 심해요",
               "잇몸이 붓고 피가 나요", "밤에 잠이 안 와요"]
NAMES = ["타이레놀정500밀리그람", "게보린정", "판콜에이내복액"]


def explain(db, sql: str, params: list) -> tuple[float, list[str]]:
    rows = db._rows("EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) " + sql, params)
    plan = [r["QUERY PLAN"] for r in rows]
    ms = next((float(p.split(":")[1].split()[0]) for p in plan if p.startswith("Execution Time")), 0.0)
    return ms, plan


def main() -> None:
    from agents.core.config import load_project_env

    load_project_env()
    import vector_tools as V

    db = V.DrugVectorDB()
    created = ""
    if "--partial-index" in sys.argv[1:]:
        t0 = time.perf_counter()
        with db.conn.cursor() as cur:
            cur.execute("SET maintenance_work_mem = '512MB'")
            cur.execute(V.PERMIT_OTC_INDEX_SQL)
            cur.execute(f"ANALYZE {db.table}")
        created = f"부분 인덱스 {V.PERMIT_OTC_INDEX} 확인·생성 {time.perf_counter() - t0:.1f}s"
    t0 = time.perf_counter()
    vec = db._embed([QUERY])[0]
    load_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    db._embed([QUERY + " 두통"])   # 모델이 올라간 뒤 새 질문 1개 임베딩 시간
    embed_ms = (time.perf_counter() - t0) * 1000
    v = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
    cols = ", ".join(V.RESULT_COLUMNS)
    order = "ORDER BY embedding <=> %s::vector LIMIT %s"
    cases = {
        "효능 문서 (drug_efficacy)":
            (f"SELECT {cols}, 1 - (embedding <=> %s::vector) AS score FROM {db.table} "
             f"WHERE doc_type = %s {order}", [v, "drug_efficacy", v, 15]),
        "허가정보 요약 (drug_permit, summary·일반·유효)":
            (f"SELECT {cols}, 1 - (embedding <=> %s::vector) AS score FROM {db.table} "
             f"WHERE doc_type = %s AND section = %s AND is_otc IS TRUE AND is_active IS TRUE {order}",
             [v, "drug_permit", "summary", v, 15]),
        "허가정보 (drug_permit, 필터 없음)":
            (f"SELECT {cols}, 1 - (embedding <=> %s::vector) AS score FROM {db.table} "
             f"WHERE doc_type = %s {order}", [v, "drug_permit", v, 15]),
        "품목코드 채우기 (_fill_item_seq)":
            (f"SELECT DISTINCT ON (k) k, item_seq, name FROM ("
             f"  SELECT regexp_replace(lower(regexp_replace(name, '\\([^)]*\\)|\\s', '', 'g')), '밀리그[램람]', 'mg', 'g') AS k, "
             f"         item_seq, name, is_otc, is_active "
             f"  FROM {db.table} WHERE doc_type = 'drug_permit' AND section = 'summary' AND chunk_index = 0"
             f") t WHERE k = ANY(%s) ORDER BY k, item_seq", [[V._norm_name(n) for n in NAMES]]),
    }
    counts = db._rows(
        f"SELECT count(*) FILTER (WHERE doc_type = 'drug_permit') AS permit, "
        f"count(*) FILTER (WHERE doc_type = 'drug_permit' AND section = 'summary') AS summary, "
        f"count(*) FILTER (WHERE doc_type = 'drug_permit' AND section = 'summary' AND is_otc AND is_active) AS otc, "
        f"count(*) FILTER (WHERE doc_type = 'drug_efficacy') AS efficacy FROM {db.table}", [])[0]
    indexes = db._rows("SELECT indexname, indexdef, pg_size_pretty(pg_relation_size(indexname::regclass)) AS size "
                       "FROM pg_indexes WHERE tablename = %s ORDER BY 1", [db.table])
    settings = {r["name"]: r["v"] for r in db._rows(   # setting+unit을 붙이면 8kB 단위가 '327688kB'처럼 보인다
        "SELECT name, current_setting(name) AS v FROM pg_settings WHERE name IN "
        "('shared_buffers', 'effective_cache_size', 'work_mem')", [])}
    table_size = db._rows(f"SELECT pg_size_pretty(pg_table_size('{db.table}')) AS t, "
                          f"pg_size_pretty(pg_total_relation_size('{db.table}')) AS total", [])[0]
    prewarm = db._rows("SELECT count(*) AS n FROM pg_available_extensions WHERE name = 'pg_prewarm'", [])[0]["n"]

    def cold(sql_tpl, extra):
        out = []
        for q in NEW_QUERIES:
            qv = "[" + ",".join(f"{x:.6f}" for x in db._embed([q])[0]) + "]"
            out.append(explain(db, sql_tpl, [qv, *extra, qv, 15])[0])
        return out
    cold_eff = cold(f"SELECT {cols}, 1 - (embedding <=> %s::vector) AS score FROM {db.table} "
                    f"WHERE doc_type = %s {order}", ["drug_efficacy"])
    cold_permit = cold(f"SELECT {cols}, 1 - (embedding <=> %s::vector) AS score FROM {db.table} "
                       f"WHERE doc_type = %s AND section = %s AND is_otc IS TRUE AND is_active IS TRUE {order}",
                       ["drug_permit", "summary"])

    lines = ["# 벡터 검색 SQL 시간 (#90)", "",
             f"pgvector {db.pgvector_version} · 모델 첫 로드 {load_s:.1f}s · 질문 1개 임베딩 {embed_ms:.0f}ms", "",
             f"- 행 수: drug_permit {counts['permit']:,} · 그중 summary {counts['summary']:,} · "
             f"summary·일반·유효 {counts['otc']:,} · drug_efficacy {counts['efficacy']:,}", "",
             f"- 설정: {', '.join(f'{k}={v}' for k, v in settings.items())} · 표 {table_size['t']} (인덱스 포함 {table_size['total']})"
             f" · pg_prewarm {'사용 가능' if prewarm else '없음'}" + (f" · {created}" if created else ""), "",
             "| 질의 | 실행 시간 (3회 중앙값) | 3회 |", "| --- | --- | --- |"]
    plans = []
    for label, (sql, params) in cases.items():
        runs = [explain(db, sql, params) for _ in range(3)]
        ms = [r[0] for r in runs]
        lines.append(f"| {label} | {statistics.median(ms):.0f}ms | {' / '.join(f'{x:.0f}' for x in ms)} |")
        plans += ["", f"### {label}", "", "```", *runs[-1][1], "```"]
    lines += ["", "## 처음 보는 질문 10개 (캐시가 덜 찬 상태)", "", "| 질의 | 중앙값 | 최대 | 10개 |", "| --- | --- | --- | --- |"]
    for label, ms in (("효능 문서", cold_eff), ("허가정보 요약·일반·유효", cold_permit)):
        lines.append(f"| {label} | {statistics.median(ms):.0f}ms | {max(ms):.0f}ms | {' / '.join(f'{x:.0f}' for x in ms)} |")
    lines += ["", "## 인덱스", "", *[f"- `{i['indexname']}` ({i['size']}): {i['indexdef']}" for i in indexes],
              "", "## 실행 계획 (3번째)", *plans]
    OUT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:24]))
    print(f"\n→ {OUT_PATH}")


if __name__ == "__main__":
    main()
