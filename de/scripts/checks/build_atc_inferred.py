"""ATC 코드가 없는 일반의약품의 ATC 추정 (#121). 효능군 필터는 ATC 모름을 맞다고 보지 않으므로(빼므로) 추정할 수 있는 것만 채운다.

추정 = 성분 구성(성분 코드 집합)이 똑같고 ATC가 있는 제품들의 ATC 중 가장 많은 것. 그 비율이 MIN_SHARE를 넘을 때만(동률이면 효능군이 갈려 추정하지 않음).
성분이 없거나 같은 성분 구성의 ATC 제품이 없으면 추정하지 않는다(필터가 켜지면 후보에서 빠짐).

실행: PILLMATE_ENV=local python de/scripts/checks/build_atc_inferred.py [--target local] [--upload]
      결과: data/atc_inferred.json, docs/atc_inferred.md
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "de" / "scripts"))
DATA_PATH = ROOT / "data" / "atc_inferred.json"
DOC_PATH = ROOT / "docs" / "atc_inferred.md"

PROBES = ["비보존시클로피록스", "시클로피록스", "네일라카", "클린스웻", "식염수"]   # sym-36 2순위 등
MIN_SHARE = 0.5

Q = """
MATCH (d:Drug) WHERE d.is_otc AND coalesce(d.is_active, true) AND coalesce(d.is_finished_drug, true)
OPTIONAL MATCH (d)-[:CONTAINS]->(i:Ingredient)
RETURN d.item_seq AS seq, d.name AS name, coalesce(d.atc_code, '') AS atc,
       collect(DISTINCT i.code) AS codes, collect(DISTINCT coalesce(i.name_kor, '')) AS ings
"""


def infer(rows: list[dict]) -> dict:
    """{품목기준코드: {atc, share, n}}. rows: seq·atc·codes."""
    by_set: dict = defaultdict(Counter)
    for r in rows:
        if r["atc"].strip() and r["codes"]:
            by_set[frozenset(r["codes"])][r["atc"].strip()] += 1
    out = {}
    for r in rows:
        if r["atc"].strip() or not r["codes"]:
            continue
        cnt = by_set.get(frozenset(r["codes"]))
        if not cnt:
            continue
        atc, top = cnt.most_common(1)[0]
        n = sum(cnt.values())
        if top / n > MIN_SHARE:   # 동률(50%)은 효능군이 갈려 추정하지 않는다
            out[str(r["seq"])] = {"atc": atc, "share": round(top / n, 2), "n": n}
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["env", "local"], default="env",
                    help="env: NEO4J_URI (PILLMATE_ENV=local이면 .env.local) / local: NEO4J_LOCAL_URI (DAG, #191)")
    ap.add_argument("--upload", action="store_true", help="silver/derived/atc_inferred/<RUN_DATE>/ 에도 올림")
    args = ap.parse_args(argv)
    from agents.core.config import load_project_env

    load_project_env()
    import graph_tools

    if args.target == "local":
        from utils_s3 import local_graph_auth
        uri, user, pw = local_graph_auth()
        rows = graph_tools.DrugGraph(uri=uri, user=user, password=pw)._run(Q)
    else:
        rows = graph_tools.DrugGraph()._run(Q)
    for r in rows:
        r["codes"] = [c for c in r["codes"] if c]
        r["ings"] = sorted(i for i in r["ings"] if i)   # Cypher collect 순서는 실행마다 달라 문서가 흔들림 (#191)
    items = infer(rows)
    missing = [r for r in rows if not r["atc"].strip()]
    unknown = [r for r in missing if str(r["seq"]) not in items]
    DATA_PATH.write_text(json.dumps({
        "_comment": "ATC가 없는 일반의약품의 추정 ATC (#121). de/scripts/checks/build_atc_inferred.py로 생성. 성분 구성이 같고 "
                    f"ATC가 있는 제품들의 최빈 ATC(비율 {MIN_SHARE} 초과). n: 그 제품 수",
        "generated": date.today().isoformat(),
        "items": dict(sorted(items.items())),
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    name = {str(r["seq"]): r for r in rows}
    prefix = Counter(v["atc"][:3] for v in items.values())
    lines = ["# ATC 없는 일반의약품의 ATC 추정 (#121)", "",
             "`de/scripts/checks/build_atc_inferred.py`로 생성. 대상: Neo4j Drug 중 is_otc·허가 유효·완제 "
             f"{len(rows)}건. 효능군 필터가 켜지면 ATC를 모르는 제품은 후보에서 뺀다.", "",
             "| 항목 | 값 |", "|---|---|",
             f"| ATC 없음 | {len(missing)} |",
             f"| 성분 없음 (추정 불가) | {sum(1 for r in missing if not r['codes'])} |",
             f"| 같은 성분 구성 제품의 ATC로 추정 | {len(items)} |",
             f"| 추정 못 함 (필터가 켜지면 제외) | {len(unknown)} |", "",
             "## 추정한 ATC 앞 3자리", "", ", ".join(f"{k}({v})" for k, v in prefix.most_common(20)), "",
             "## 추정한 제품 (앞 40개)", "", "| 제품 | 추정 ATC | 비율 | 같은 성분 제품 수 |", "|---|---|---|---|"]
    lines += [f"| {name[s]['name']} | {v['atc']} | {v['share']:.0%} | {v['n']} |"
              for s, v in sorted(items.items(), key=lambda x: name[x[0]]["name"])[:40]]
    lines += ["", "## 추정 못 한 제품 (앞 60개)", "", "| 제품 | 성분 (앞 4개) |", "|---|---|"]
    lines += [f"| {r['name']} | {', '.join(r['ings'][:4]) or '-'} |" for r in sorted(unknown, key=lambda r: r["name"])[:60]]
    lines += ["", "## 확인용 제품", "", "| 제품 | ATC | 추정 ATC |", "|---|---|---|"]
    for p in PROBES:
        for r in [x for x in rows if p in (x["name"] or "")][:3]:
            lines.append(f"| {r['name']} | {r['atc'] or '-'} | {(items.get(str(r['seq'])) or {}).get('atc', '-')} |")
    lines.append("")
    DOC_PATH.write_text("\n".join(lines), encoding="utf-8")
    if args.upload:
        from utils_s3 import upload_derived
        print("업로드:", upload_derived(DATA_PATH, "atc_inferred"))
    print(DATA_PATH, "missing", len(missing), "inferred", len(items), "unknown", len(unknown))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
