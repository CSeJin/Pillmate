"""
[PIPELINE] 판단 근거 일원화 점검: drugs.json ↔ Neo4j ↔ PostgreSQL (#24-3)
=====
drugs.json을 지우기 전에(#24-4) 두 가지를 숫자로 확인한다.

  1. 병용금기: drugs.json combination_contraindication(제품 → 상대 제품) 중 Neo4j CONTRAINDICATED_WITH에 없는 성분 쌍
     원인 분류
       graph            그래프에 같은 성분 쌍이 있음 (일치)
       normalization    염·원료 표기를 떼야 일치 (성분명 정규화 차이)
       partner_unknown  상대 제품의 성분을 알 수 없음 (그래프에 제품 없음 + 제품명에 성분 표기 없음)
       product_unknown  카탈로그 제품의 성분 목록이 비어 있음
       missing          그래프에 쌍이 없음 → DUR 버전 차이 후보, ETL 확인 대상

  2. 제품 범위: PostgreSQL 추천 검색 대상(drug_efficacy, drug_permit summary 일반의약품·유효) 제품 중
     Neo4j에 없거나 성분(CONTAINS)이 없는 제품. 이런 제품은 검색에 걸려도 안전 검사를 못 해 추천될 수 없다 (평가 sym-07)

결과: de/eval_results/catalog_graph_diff_{YYYYMMDD_HHMM}.json + .md, 화면 요약

사용:
  python pipeline/diff_catalog_graph.py                # 로컬 Neo4j + 로컬 PostgreSQL
  python pipeline/diff_catalog_graph.py --skip-pg      # 병용금기 비교만
  python pipeline/diff_catalog_graph.py --products-only --max-gap-ratio 0.02 --upload
      # DAG(#191): 제품 범위만(예전 drugs.json 안 씀). 그래프에 없거나 성분 없는 검색 대상 비율이 기준을 넘으면 exit 1,
      # 리포트는 gold/reports/<RUN_DATE>/catalog_graph_diff.{md,json}
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[3]
CATALOG = ROOT / "tests" / "fixtures" / "legacy_drugs.json"   # 예전 data/drugs.json (#24-4에서 테스트 고정 데이터로 이동)
OUT_DIR = ROOT / "de" / "eval_results"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from export_drug_lexicon import strip_salt  # noqa: E402

_NOT_INGREDIENT = re.compile(r"수출|1회용|일회용|^\d|mg|mL|밀리|그램|%|주사|점안|무보존|프리필드", re.I)
HERBAL_RE = re.compile(r"(환|탕|산|음|고|단)(\(|\)|$)|한방|생약|엑스(과립|산|정)?")


def canon(name: str) -> str:
    """비교용 성분명: 공백 제거, 괄호 속 원료 표기 제거"""
    n = re.sub(r"\s+", "", name or "")
    n = re.sub(r"\((미분화|제피세립|과립|세립|분말|결정|직타용|코팅과립)\)", "", n)
    return n


def loose(name: str) -> str:
    """정규화 차이 판별용: 염·수화물까지 뗀 이름"""
    return strip_salt(canon(name))


def ingredients_in_name(product_name: str) -> list[str]:
    """'네오메토주(메토트렉세이트)(수출명:…)' → ['메토트렉세이트'] (상대 제품이 그래프에 없을 때 대체)"""
    out = []
    for inner in re.findall(r"\(([^()]+)\)", product_name or ""):
        for part in re.split(r"[,·/+]", inner):
            part = re.sub(r"\s+", "", part)
            if 2 <= len(part) <= 30 and re.fullmatch(r"[가-힣A-Za-z\-]+", part) and not _NOT_INGREDIENT.search(part):
                out.append(part)
    return out


def diff_contraindications(catalog: Iterable[dict], partner_ingredients: dict[str, list[str]],
                           graph_pairs: set[frozenset],
                           product_ingredients: dict[str, list[str]] | None = None) -> dict:
    """
    catalog: drugs.json 항목 (name_ko, ingredient, combination_contraindication)
    partner_ingredients: 상대 제품명(공백 제거) → 그래프 성분명 (그래프에 없으면 키 없음)
    graph_pairs: Neo4j CONTRAINDICATED_WITH 성분명 쌍 (canon)
    product_ingredients: 카탈로그 drug_id(item_seq) → 그래프 성분명 (drugs.json ingredient가 비어 있을 때)
    → 성분 쌍 단위로 원인 분류
    """
    product_ingredients = product_ingredients or {}
    loose_pairs = {frozenset(loose(x) for x in p) for p in graph_pairs}
    by_pair: dict[frozenset, dict] = {}
    entry_status = Counter()
    for d in catalog:
        mine = [canon(x) for x in (d.get("ingredient") or product_ingredients.get(str(d.get("drug_id")))
                                     or ingredients_in_name(d.get("name_ko") or "")) if x]
        for partner in d.get("combination_contraindication") or []:
            key = re.sub(r"\s+", "", partner)
            theirs = [canon(x) for x in partner_ingredients.get(key) or ingredients_in_name(partner)]
            if not mine:
                entry_status["product_unknown"] += 1
                continue
            if not theirs:
                entry_status["partner_unknown"] += 1
                continue
            pairs = [frozenset((a, b)) for a in mine for b in theirs if a != b]
            if any(p in graph_pairs for p in pairs):
                entry_status["graph"] += 1
                continue
            if any(frozenset(loose(x) for x in p) in loose_pairs for p in pairs):
                status = "normalization"
            else:
                status = "missing"
            entry_status[status] += 1
            for p in pairs:
                rec = by_pair.setdefault(p, {"pair": sorted(p), "status": status, "examples": []})
                if len(rec["examples"]) < 3:
                    rec["examples"].append(f"{d.get('name_ko')} ↔ {partner}")
    pairs = sorted(by_pair.values(), key=lambda r: (r["status"], r["pair"]))
    return {
        "entries": dict(entry_status),
        "pairs": {s: [p for p in pairs if p["status"] == s] for s in ("normalization", "missing")},
    }


def diff_products(pg_items: list[dict], graph_items: dict[str, int]) -> dict:
    """pg_items: [{item_seq, name, doc_type}], graph_items: item_seq → 성분 수 (그래프에 없으면 키 없음)"""
    status = defaultdict(list)
    for r in pg_items:
        seq = r.get("item_seq")
        if not seq:
            st = "no_item_seq"
        elif seq not in graph_items:
            st = "not_in_graph"
        elif graph_items[seq] == 0:
            st = "no_ingredients"
        else:
            st = "ok"
        status[st].append(r)
    gap = status["not_in_graph"] + status["no_ingredients"]
    herbal = [r for r in gap if HERBAL_RE.search(r.get("name") or "")]
    return {
        "counts": {k: len(v) for k, v in status.items()},
        "gap_herbal": len(herbal),
        "samples": {k: [r["name"] for r in v[:15]] for k, v in status.items() if k != "ok"},
    }


# ── 실행 ──────────────────────────────────────────────────────────────

Q_PAIRS = "MATCH (a:Ingredient)-[:CONTRAINDICATED_WITH]-(b:Ingredient) RETURN a.name_kor AS a, b.name_kor AS b"
Q_PARTNERS = """
UNWIND $names AS n
MATCH (d:Drug) WHERE replace(d.name, ' ', '') = n
MATCH (d)-[:CONTAINS]->(i:Ingredient)
RETURN n AS name, collect(DISTINCT i.name_kor) AS ingredients
"""
Q_ITEM_INGR = """
UNWIND $seqs AS s
MATCH (d:Drug {item_seq: s})-[:CONTAINS]->(i:Ingredient)
RETURN s AS item_seq, collect(DISTINCT i.name_kor) AS ingredients
"""
Q_ITEMS = """
UNWIND $seqs AS s
MATCH (d:Drug {item_seq: s})
OPTIONAL MATCH (d)-[c:CONTAINS]->(:Ingredient)
RETURN s AS item_seq, count(c) AS n
"""
SQL_PG_ITEMS = """
SELECT DISTINCT ON (coalesce(item_seq, name)) item_seq, name, doc_type
FROM {table}
WHERE (doc_type = 'drug_efficacy')
   OR (doc_type = 'drug_permit' AND section = 'summary' AND is_otc AND is_active)
ORDER BY coalesce(item_seq, name), doc_type
"""


def gap_ratio(products: dict) -> float:
    """검색 대상 중 그래프에 없거나 성분이 없는 제품 비율 (item_seq 없는 문서는 분모에서 뺌)"""
    c = products["counts"]
    gap = c.get("not_in_graph", 0) + c.get("no_ingredients", 0)
    total = gap + c.get("ok", 0)
    return gap / total if total else 0.0


def to_markdown(rep: dict) -> str:
    lines = [f"# 판단 근거 점검: Neo4j ↔ PostgreSQL ({rep['checked_at']})", ""]
    if "contraindication" in rep:
        c = rep["contraindication"]
        e = c["entries"]
        total = sum(e.values()) or 1
        lines += ["## 1. 병용금기 (drugs.json 제품→상대 제품 항목)", "",
                  "| 분류 | 항목 수 | 비율 |", "| --- | --- | --- |"]
        for k in ("graph", "normalization", "missing", "partner_unknown", "product_unknown"):
            lines.append(f"| {k} | {e.get(k, 0):,} | {e.get(k, 0) / total:.1%} |")
        for k in ("normalization", "missing"):
            lines += ["", f"### {k} 성분 쌍 {len(c['pairs'][k])}개 (상위 30)", ""]
            lines += [f"- {' + '.join(p['pair'])} — 예: {p['examples'][0]}" for p in c["pairs"][k][:30]]
    if "products" in rep:
        p = rep["products"]
        lines += ["", "## 2. 제품 범위 (PostgreSQL 추천 검색 대상 → Neo4j)", "",
                  "| 분류 | 제품 수 |", "| --- | --- |"]
        lines += [f"| {k} | {v:,} |" for k, v in sorted(p["counts"].items())]
        lines += ["", f"그래프에 없거나 성분 없는 제품 비율: {gap_ratio(p):.2%} · 그중 한방제제 추정: {p['gap_herbal']:,}"]
        for k, names in p["samples"].items():
            lines += ["", f"### {k} 예시", ""] + [f"- {n}" for n in names]
    return "\n".join(lines) + "\n"


def probe(names: list[str], uri, user, pw, DrugGraph) -> int:
    from vector_tools import DrugVectorDB, TABLE  # noqa: E402

    with DrugVectorDB() as db, DrugGraph(uri=uri, user=user, password=pw) as g:
        for name in names:
            rows = db._rows(f"SELECT DISTINCT doc_type, section, item_seq, name, is_otc, is_active FROM {TABLE} "
                            f"WHERE replace(name, ' ', '') LIKE %s ORDER BY item_seq NULLS FIRST LIMIT 20",
                            [f"%{name.replace(' ', '')}%"])
            print(f"\n== {name}: PostgreSQL 문서 {len(rows)}건")
            for r in rows:
                st = g.check_status(r["item_seq"]) if r.get("item_seq") else {"status": "item_seq 없음", "ingredients": []}
                print(f"  {r['doc_type']:16} {r['section'] or '':8} seq={r['item_seq']} otc={r['is_otc']} "
                      f"active={r['is_active']} | 그래프 {st['status']} 성분 {len(st.get('ingredients') or [])} | {r['name']}")
            for d in g.find_drug(name, limit=5):
                print(f"  그래프 find_drug: seq={d['item_seq']} otc={d.get('is_otc')} active={d.get('is_active')} | {d['name']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="drugs.json ↔ Neo4j ↔ PostgreSQL 점검")
    ap.add_argument("--target", choices=["local", "aura"], default="local")
    ap.add_argument("--skip-pg", action="store_true")
    ap.add_argument("--probe", nargs="*", default=[], help="제품명 일부: PG 문서의 item_seq·doc_type과 그래프 상태 출력")
    ap.add_argument("--products-only", action="store_true", help="제품 범위만 (예전 drugs.json 병용금기 비교 안 함, #191)")
    ap.add_argument("--max-gap-ratio", type=float, help="그래프에 없거나 성분 없는 검색 대상 비율이 이 값을 넘으면 exit 1")
    ap.add_argument("--upload", action="store_true", help="gold/reports/<RUN_DATE>/catalog_graph_diff.{md,json} 업로드")
    args = ap.parse_args(argv)
    if args.products_only and args.skip_pg:
        ap.error("--products-only와 --skip-pg는 같이 쓸 수 없음")

    # config/.env(+ PILLMATE_ENV=local이면 .env.local)의 PG_*·NEO4J_* 읽기
    sys.path.insert(0, str(ROOT))
    from agents.core.config import load_project_env  # noqa: E402
    load_project_env()
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from graph_tools import DrugGraph  # noqa: E402

    if args.target == "local":
        uri, user, pw = (os.getenv("NEO4J_LOCAL_URI", "bolt://localhost:7687"), "neo4j",
                         os.getenv("NEO4J_LOCAL_PASSWORD", "neo4j111"))
    else:
        uri, user, pw = os.getenv("NEO4J_URI"), os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD")

    if args.probe:
        return probe(args.probe, uri, user, pw, DrugGraph)

    rep: dict = {"checked_at": datetime.now().isoformat(timespec="seconds"), "neo4j": uri}
    with DrugGraph(uri=uri, user=user, password=pw) as g:
        if not args.products_only:
            contraindication_part(g, rep)
        if not args.skip_pg:
            from vector_tools import DrugVectorDB, TABLE  # noqa: E402

            with DrugVectorDB() as db:
                pg_items = db._rows(SQL_PG_ITEMS.format(table=TABLE), [])
            seqs = sorted({r["item_seq"] for r in pg_items if r.get("item_seq")})
            graph_items = {}
            for i in range(0, len(seqs), 5000):
                for r in g._run(Q_ITEMS, seqs=seqs[i:i + 5000]):
                    graph_items[r["item_seq"]] = r["n"]
            rep["products"] = diff_products(pg_items, graph_items)
            rep["products"]["gap_ratio"] = round(gap_ratio(rep["products"]), 4)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    body = json.dumps(rep, ensure_ascii=False, indent=1, default=list)
    (OUT_DIR / f"catalog_graph_diff_{stamp}.json").write_text(body, encoding="utf-8")
    md = to_markdown(rep)
    (OUT_DIR / f"catalog_graph_diff_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
    print(f"결과: {OUT_DIR / f'catalog_graph_diff_{stamp}.md'}")
    if args.upload:
        from utils_s3 import BUCKET, get_s3_client, run_date  # noqa: E402
        s3 = get_s3_client()
        for ext, data, ctype in (("json", body, "application/json"), ("md", md, "text/markdown")):
            key = f"gold/reports/{run_date()}/catalog_graph_diff.{ext}"
            s3.put_object(Bucket=BUCKET, Key=key, Body=data.encode("utf-8"), ContentType=f"{ctype}; charset=utf-8")
            print(f"업로드: s3://{BUCKET}/{key}")
    if args.max_gap_ratio is not None and "products" in rep and rep["products"]["gap_ratio"] > args.max_gap_ratio:
        print(f"❌ 그래프에 없거나 성분 없는 검색 대상 {rep['products']['gap_ratio']:.2%} > 기준 {args.max_gap_ratio:.2%}")
        return 1
    return 0


def contraindication_part(g, rep: dict) -> None:
    """1. 예전 drugs.json 병용금기 ↔ 그래프 (#24-3). 고정 데이터 정리(#197) 전까지만 쓸 수 있음"""
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    partners = sorted({re.sub(r"\s+", "", p) for d in catalog for p in d.get("combination_contraindication") or []})
    print(f"카탈로그 {len(catalog):,}개, 상대 제품 {len(partners):,}개")
    graph_pairs = {frozenset((canon(r["a"]), canon(r["b"]))) for r in g._run(Q_PAIRS) if r["a"] and r["b"]}
    partner_ingr = {}
    for i in range(0, len(partners), 2000):
        for r in g._run(Q_PARTNERS, names=partners[i:i + 2000]):
            partner_ingr[r["name"]] = r["ingredients"]
    cat_seqs = sorted({str(d["drug_id"]) for d in catalog if d.get("drug_id")})
    product_ingr = {}
    for i in range(0, len(cat_seqs), 5000):
        for r in g._run(Q_ITEM_INGR, seqs=cat_seqs[i:i + 5000]):
            product_ingr[r["item_seq"]] = r["ingredients"]
    rep["contraindication"] = diff_contraindications(catalog, partner_ingr, graph_pairs, product_ingr)
    rep["contraindication"]["products_resolved"] = f"{len(product_ingr):,}/{len(cat_seqs):,}"
    rep["contraindication"]["graph_pairs"] = len(graph_pairs)
    rep["contraindication"]["partners_resolved"] = f"{len(partner_ingr):,}/{len(partners):,}"


if __name__ == "__main__":
    sys.exit(main())
