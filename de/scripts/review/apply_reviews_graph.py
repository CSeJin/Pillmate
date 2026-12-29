"""검수 기록(reviews.csv)을 그래프에 바로 반영 (#145). 라벨 ETL을 다시 돌리지 않음.

  O → 간선 reviewed=true, confidence='reviewed'
  X → 간선 삭제 (INTERACTS_CAUTION / INTERACTS_CAUTION_CLASS)
다음 `etl_label_interaction.py --review reviews.csv --upload` + `load_graph.py --only-label`과 결과가 같다.

  docker compose run --rm tools python review/apply_reviews_graph.py --local [--dry-run]
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import reviews as R  # noqa: E402

CLASS_PREFIX = "C:"
Q = {
    ("direct", "O"): """
        UNWIND $rows AS r
        MATCH (a:Ingredient {code: r.a})-[e:INTERACTS_CAUTION]-(b:Ingredient {code: r.b})
        SET e.reviewed = true, e.confidence = 'reviewed'
        RETURN count(DISTINCT e) AS n""",
    ("direct", "X"): """
        UNWIND $rows AS r
        MATCH (a:Ingredient {code: r.a})-[e:INTERACTS_CAUTION]-(b:Ingredient {code: r.b})
        WITH DISTINCT e DELETE e
        RETURN count(*) AS n""",
    ("class", "O"): """
        UNWIND $rows AS r
        MATCH (i:Ingredient {code: r.a})-[e:INTERACTS_CAUTION_CLASS]->(c:DrugClass {name: r.cls})
        SET e.reviewed = true, e.confidence = 'reviewed'
        RETURN count(DISTINCT e) AS n""",
    ("class", "X"): """
        UNWIND $rows AS r
        MATCH (i:Ingredient {code: r.a})-[e:INTERACTS_CAUTION_CLASS]->(c:DrugClass {name: r.cls})
        WITH DISTINCT e DELETE e
        RETURN count(*) AS n""",
}


def batches(reviews: dict[tuple, dict]) -> dict[tuple, list[dict]]:
    """검수 기록 → (direct|class, O|X)별 행. 계열은 성분 → C:계열 방향"""
    out: dict[tuple, list] = {k: [] for k in Q}
    for r in reviews.values():
        d = R.decision(r)
        if d not in ("O", "X"):
            continue
        a, b = r["subject_code"], r["partner_code"]
        if b.startswith(CLASS_PREFIX) or a.startswith(CLASS_PREFIX):
            ing, cls = (a, b) if b.startswith(CLASS_PREFIX) else (b, a)
            out[("class", d)].append({"a": ing, "cls": cls[len(CLASS_PREFIX):]})
        else:
            out[("direct", d)].append({"a": a, "b": b})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reviews", default=str(R.REVIEWS))
    ap.add_argument("--local", action="store_true", help="로컬 Neo4j (load_graph.py --local과 같은 접속)")
    ap.add_argument("--dry-run", action="store_true", help="그래프를 바꾸지 않고 건수만")
    args = ap.parse_args()
    groups = batches(R.load(Path(args.reviews)))
    for k, rows in groups.items():
        print(f"  검수 {k[0]:6} {k[1]}: {len(rows):,}쌍")
    if args.dry_run:
        return
    from dotenv import load_dotenv
    from neo4j import GraphDatabase

    load_dotenv(HERE.parents[2] / "config" / ".env", override=False)
    if args.local:
        uri, user, pw = (os.getenv("NEO4J_LOCAL_URI", "bolt://localhost:7687"), "neo4j",
                         os.getenv("NEO4J_LOCAL_PASSWORD", "neo4j111"))
    else:
        uri, user, pw = os.getenv("NEO4J_URI", "bolt://localhost:7687"), os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD")
    driver = GraphDatabase.driver(uri, auth=(user, pw))
    try:
        with driver.session() as s:
            for k, rows in groups.items():
                if rows:
                    n = s.run(Q[k], rows=rows).single()["n"]
                    print(f"  반영 {k[0]:6} {k[1]}: 간선 {n:,}개 ({'reviewed' if k[1] == 'O' else '삭제'})")
    finally:
        driver.close()
    print(f"완료 → {uri}")


if __name__ == "__main__":
    main()
