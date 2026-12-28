"""약학정보원 문서가 검색에서 맡는 몫과 빼면 대신할 문서가 있는지 (#91).

실행: PILLMATE_ENV=local python de/scripts/checks/check_kpic_coverage.py
      결과: docs/kpic_coverage.md

- doc_type × source_name 문서 수
- 일반의약품(허가 유효, 수출용 제외) 중 효능 문서가 e약은요에 있는 제품 / 약학정보원에만 있는 제품 / 둘 다 없는 제품
  (둘 다 없어도 허가정보 요약 drug_permit summary는 모든 제품에 있어 검색된다)
- 약학정보원을 뺄 때 증상 검색 상위 결과가 얼마나 바뀌는지 (평가셋 증상 문항의 첫 사용자 말)
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "de" / "scripts"))
OUT_PATH = ROOT / "docs" / "kpic_coverage.md"
CASES = ROOT / "evaluation" / "eval-v2.json"
KPIC = "약학정보원"
NORM = ("regexp_replace(lower(regexp_replace(name, '\\([^)]*\\)|\\s', '', 'g')), '밀리그[램람]', 'mg', 'g')")


def counts(db) -> list[dict]:
    return db._rows(f"SELECT doc_type, coalesce(source_name, '') AS source, count(*) AS n FROM {db.table} "
                    "GROUP BY 1, 2 ORDER BY 1, 3 DESC", [])


def product_coverage(db) -> dict:
    otc = db._rows(
        f"SELECT DISTINCT ON (item_seq) item_seq, name, {NORM} AS k FROM {db.table} "
        "WHERE doc_type = 'drug_permit' AND section = 'summary' AND is_otc IS TRUE AND is_active IS TRUE "
        "AND position('수출용' in name) = 0 ORDER BY item_seq, chunk_index", [])
    eff = db._rows(
        f"SELECT DISTINCT coalesce(item_seq, '') AS item_seq, {NORM} AS k, coalesce(source_name, '') AS source "
        f"FROM {db.table} WHERE doc_type = 'drug_efficacy'", [])
    by_seq, by_name = defaultdict(set), defaultdict(set)
    for r in eff:
        src = "kpic" if KPIC in r["source"] else "eyak"
        if r["item_seq"]:
            by_seq[r["item_seq"]].add(src)
        by_name[r["k"]].add(src)
    groups = Counter()
    kpic_only = []
    for p in otc:
        srcs = by_seq.get(p["item_seq"], set()) | by_name.get(p["k"], set())
        key = "eyak" if "eyak" in srcs else "kpic_only" if "kpic" in srcs else "permit_only"
        groups[key] += 1
        if key == "kpic_only":
            kpic_only.append(p["name"])
    kpic_docs = sum(1 for r in eff if KPIC in r["source"])
    kpic_matched = sum(1 for r in eff if KPIC in r["source"] and r["k"] in {p["k"] for p in otc})
    return {"otc": len(otc), "groups": groups, "kpic_only": kpic_only,
            "kpic_eff_docs": kpic_docs, "kpic_eff_matched": kpic_matched}


def first_turns() -> list[tuple[str, str]]:
    data = json.loads(CASES.read_text(encoding="utf-8"))
    cases = data["cases"] if isinstance(data, dict) else data
    out = []
    for c in cases:
        if c.get("category") != "symptom":
            continue
        out.append((c["id"], (c.get("messages") or [""])[0]))
    return out


def search_shift(with_kpic, without, k: int = 10) -> list[dict]:
    rows = []
    for cid, text in first_turns():
        if not text:
            continue
        a = with_kpic.search_drugs(text, top_k=k)
        b = without.search_drugs(text, top_k=k)
        sa = [r.get("item_seq") for r in a]
        sb = [r.get("item_seq") for r in b]
        rows.append({"id": cid, "n_with": len(sa), "n_without": len(sb),
                     "kpic_in_top": sum(1 for r in a if KPIC in (r.get("source_name") or "")),
                     "same_top1": bool(sa and sb and sa[0] == sb[0]),
                     "overlap": len(set(sa) & set(sb))})
    return rows


def main() -> None:
    from agents.core.config import load_project_env

    load_project_env()   # PILLMATE_ENV=local → config/.env.local 먼저 (vector_tools는 config/.env만 읽는다)
    from vector_tools import DrugVectorDB

    with_kpic = DrugVectorDB(exclude_sources=[])
    sources = sorted({r["source"] for r in counts(with_kpic) if KPIC in r["source"]})
    without = DrugVectorDB(embed_fn=with_kpic._embed, exclude_sources=sources)   # 모델은 한 번만 올린다

    table = counts(with_kpic)
    cov = product_coverage(with_kpic)
    shift = search_shift(with_kpic, without)

    lines = ["# 약학정보원 문서 비중과 대체 문서 (#91)", "",
             f"pgvector {with_kpic.pgvector_version} · 약학정보원 source_name: {', '.join(sources) or '없음'}", "",
             "## doc_type × 출처 문서 수", "", "| doc_type | 출처 | 문서 수 |", "| --- | --- | --- |"]
    lines += [f"| {r['doc_type']} | {r['source'] or '(없음)'} | {r['n']:,} |" for r in table]
    g = cov["groups"]
    lines += ["", "## 일반의약품의 효능 문서 출처 (허가 유효, 수출용 제외)", "",
              "| 구분 | 제품 수 | 비율 |", "| --- | --- | --- |"]
    for key, label in (("eyak", "e약은요 효능 문서 있음"), ("kpic_only", "약학정보원 효능 문서에만 있음"),
                       ("permit_only", "효능 문서 없음 (허가정보 요약만)")):
        lines.append(f"| {label} | {g[key]:,} | {g[key] / max(cov['otc'], 1):.1%} |")
    lines += [f"| 합계 | {cov['otc']:,} | |", "",
              f"- 약학정보원 효능 문서 {cov['kpic_eff_docs']:,}개 중 일반의약품 이름과 맞는 문서 {cov['kpic_eff_matched']:,}개",
              "- 모든 일반의약품에 허가정보 요약(drug_permit summary)이 있어, 약학정보원을 빼도 제품 자체는 검색 대상에 남는다",
              f"- 약학정보원에만 있는 제품 예: {', '.join(cov['kpic_only'][:15]) or '없음'}", ""]
    n = len(shift)
    lines += ["## 증상 문항 첫 말의 검색 상위 10개 변화 (search_drugs)", "",
              f"- 문항 {n}개 · 약학정보원 문서가 상위 10개에 든 문항 {sum(1 for r in shift if r['kpic_in_top'])}개 "
              f"(평균 {sum(r['kpic_in_top'] for r in shift) / max(n, 1):.1f}개)",
              f"- 1순위 같음 {sum(r['same_top1'] for r in shift)}/{n} · 상위 10개 겹침 평균 "
              f"{sum(r['overlap'] for r in shift) / max(n, 1):.1f}개",
              f"- 결과 수가 10개보다 적어진 문항 {sum(1 for r in shift if r['n_without'] < r['n_with'])}개", "",
              "| id | 약학정보원 문서(상위 10) | 1순위 같음 | 겹침 |", "| --- | --- | --- | --- |"]
    lines += [f"| {r['id']} | {r['kpic_in_top']} | {'O' if r['same_top1'] else 'X'} | {r['overlap']} |"
              for r in shift if r["kpic_in_top"] or not r["same_top1"]]
    OUT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:40]))
    print(f"\n→ {OUT_PATH}")


if __name__ == "__main__":
    main()
