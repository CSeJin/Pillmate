"""벡터 검색 SQL이 어디서 느린지 (#90): search_drugs가 쓰는 질의를 EXPLAIN ANALYZE로 3번씩 잰다.

실행: PILLMATE_ENV=local python de/scripts/checks/diag_vector_speed.py
      결과: docs/vector_speed.md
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
NAMES = ["타이레놀정500밀리그람", "게보린정", "판콜에이내복액"]


def explain(db, sql: str, params: list) -> tuple[float, list[str]]:
    rows = db._rows("EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) " + sql, params)
    plan = [r["QUERY PLAN"] for r in rows]
    ms = next((float(p.split(":")[1].split()[0]) for p in plan if p.startswith("Execution Time")), 0.0)
    return ms, plan


def main() -> None:
    from agents.config import load_project_env

    load_project_env()
    import vector_tools as V

    db = V.DrugVectorDB()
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
    indexes = db._rows("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = %s ORDER BY 1", [db.table])

    lines = ["# 벡터 검색 SQL 시간 (#90)", "",
             f"pgvector {db.pgvector_version} · 모델 첫 로드 {load_s:.1f}s · 질문 1개 임베딩 {embed_ms:.0f}ms", "",
             f"- 행 수: drug_permit {counts['permit']:,} · 그중 summary {counts['summary']:,} · "
             f"summary·일반·유효 {counts['otc']:,} · drug_efficacy {counts['efficacy']:,}", "",
             "| 질의 | 실행 시간 (3회 중앙값) | 3회 |", "| --- | --- | --- |"]
    plans = []
    for label, (sql, params) in cases.items():
        runs = [explain(db, sql, params) for _ in range(3)]
        ms = [r[0] for r in runs]
        lines.append(f"| {label} | {statistics.median(ms):.0f}ms | {' / '.join(f'{x:.0f}' for x in ms)} |")
        plans += ["", f"### {label}", "", "```", *runs[-1][1], "```"]
    lines += ["", "## 인덱스", "", *[f"- `{i['indexname']}`: {i['indexdef']}" for i in indexes], "", "## 실행 계획 (3번째)", *plans]
    OUT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:14]))
    print(f"\n→ {OUT_PATH}")


if __name__ == "__main__":
    main()
