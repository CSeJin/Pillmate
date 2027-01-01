"""한약재 성분 목록 만들기 (#103 남은 일). 이름이 처방명 꼴이 아닌 생약 제제(가스트큐정·지펙트세립 등)를 성분으로 판별한다.

한약재 = 그 성분이 든 제품의 절반 이상이 처방명 꼴 생약 제제이고, 처방명 꼴 생약 제제 2개 이상에 들어 있는 성분.
(처음 정의 "ATC 7자리 제품에 한 번도 없는 성분"은 감초·작약·길경을 빼고 시트룰린말산염을 넣어 버려 바꿨다)
제품은 성분이 모두 한약재이고 ATC가 7자리가 아니면 생약 제제로 본다 (agents/efficacy_filter.is_herbal).

실행: PILLMATE_ENV=local python de/scripts/checks/build_herbal_ingredients.py [--target local] [--upload]
      결과: data/herbal_ingredients.json, docs/herbal_ingredients.md
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "de" / "scripts"))
DATA_PATH = ROOT / "data" / "herbal_ingredients.json"
DOC_PATH = ROOT / "docs" / "herbal_ingredients.md"

# 평가 실패 문항의 1순위와, 생약이 아니어야 하는 대표 제품
PROBES = ["가스트큐", "지펙트", "감바로", "부채표십신탕", "쌍화", "위청수", "까스활명수", "베아제", "훼스탈",
          "타이레놀", "판콜", "게보린", "케토톱", "혜민고카타플라스마", "동의고카타플라스마", "센나"]

MIN_SHARE = 0.5      # 그 성분이 든 제품 중 처방명 꼴 생약 제제 비율
MIN_PRODUCTS = 2     # 처방명 꼴 생약 제제 최소 개수

Q = """
MATCH (d:Drug) WHERE d.is_otc AND coalesce(d.is_active, true) AND coalesce(d.is_finished_drug, true)
OPTIONAL MATCH (d)-[:CONTAINS]->(i:Ingredient)
RETURN d.name AS name, coalesce(d.atc_code, '') AS atc, collect(DISTINCT coalesce(i.name_kor, '')) AS ings
"""


def _n(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["env", "local"], default="env",
                    help="env: NEO4J_URI (PILLMATE_ENV=local이면 .env.local) / local: NEO4J_LOCAL_URI (DAG, #191)")
    ap.add_argument("--upload", action="store_true", help="silver/derived/herbal_ingredients/<RUN_DATE>/ 에도 올림")
    args = ap.parse_args(argv)
    from agents.core.config import load_project_env
    from agents.pipeline.efficacy_filter import _herbal

    load_project_env()
    import graph_tools

    name_re, ingredient_re, substance_len = _herbal()
    if args.target == "local":
        from utils_s3 import local_graph_auth
        uri, user, pw = local_graph_auth()
        rows = graph_tools.DrugGraph(uri=uri, user=user, password=pw)._run(Q)
    else:
        rows = graph_tools.DrugGraph()._run(Q)
    for r in rows:
        r["ings"] = sorted(i for i in r["ings"] if i)   # Cypher collect 순서는 실행마다 달라 문서가 흔들림 (#191)
        r["by_name"] = bool(name_re.search(r["name"] or "")) or any(ingredient_re.search(i) for i in r["ings"])
        r["substance"] = len(r["atc"].strip()) >= substance_len

    in_herbal = Counter(_n(i) for r in rows if r["by_name"] and not r["substance"] for i in {_n(x) for x in r["ings"]})
    in_all = Counter(i for r in rows for i in {_n(x) for x in r["ings"]})
    share = {i: in_herbal[i] / in_all[i] for i in in_herbal if i}
    herbs = sorted(i for i, s in share.items() if s >= MIN_SHARE and in_herbal[i] >= MIN_PRODUCTS)
    herb_set = set(herbs)

    def by_ingredient(r):
        return bool(r["ings"]) and not r["substance"] and all(_n(i) in herb_set for i in r["ings"])

    new = [r for r in rows if not r["by_name"] and by_ingredient(r)]
    DATA_PATH.write_text(json.dumps({
        "_comment": "한약재 성분 (#103). de/scripts/checks/build_herbal_ingredients.py로 생성. 그 성분이 든 제품의 절반 이상이 "
                    "처방명 꼴 생약 제제이고 그런 제품 2개 이상에 든 성분(띄어쓰기 제거). 성분이 모두 여기 있고 ATC가 7자리가 아니면 생약 제제",
        "generated": date.today().isoformat(),
        "ingredients": herbs,
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    excluded = sorted(((in_herbal[i], i) for i in share if i not in herb_set), reverse=True)[:25]
    lines = ["# 한약재 성분 목록 (#103 남은 일)", "",
             "`de/scripts/checks/build_herbal_ingredients.py`로 생성. 대상: Neo4j Drug 중 is_otc·허가 유효·완제 "
             f"{len(rows)}건.", "",
             "| 항목 | 값 |", "|---|---|",
             f"| 처방명 꼴·처방 엑스로 생약 판별 (기존) | {sum(r['by_name'] and not r['substance'] for r in rows)} |",
             f"| 그 제품들의 성분 종류 | {len(in_herbal)} |",
             f"| 그중 생약 비율 {MIN_SHARE:.0%} 미만이거나 생약 {MIN_PRODUCTS}개 미만 (제외) | {len(in_herbal) - len(herbs)} |",
             f"| 한약재 목록 | {len(herbs)} |",
             f"| 성분이 모두 한약재라 새로 생약으로 보는 제품 | {len(new)} |", "",
             "## 제외된 성분 (처방명 꼴 제품 수 많은 순)", "",
             "성분(처방명 꼴 생약 수/그 성분이 든 전체 제품 수)", "",
             ", ".join(f"{i}({c}/{in_all[i]})" for c, i in excluded), "",
             "## 목록에 든 성분 중 전체 제품이 많은 순 (앞 25개)", "",
             ", ".join(f"{i}({in_herbal[i]}/{in_all[i]})" for i in sorted(herbs, key=lambda x: -in_all[x])[:25]), "",
             "## 새로 생약으로 보는 제품 (앞 40개)", "", "| 제품 | ATC | 성분 (앞 6개) |", "|---|---|---|"]
    lines += [f"| {r['name']} | {r['atc'] or '-'} | {', '.join(r['ings'][:6])} |"
              for r in sorted(new, key=lambda r: r["name"])[:40]]
    lines += ["", "## 확인용 제품", "", "| 제품 | ATC | 기존 판별 | 성분 판별 | 한약재 아닌 성분 |", "|---|---|---|---|---|"]
    for p in PROBES:
        for r in [x for x in rows if p in (x["name"] or "")][:2]:
            other = [i for i in r["ings"] if _n(i) not in herb_set][:4]
            lines.append(f"| {r['name']} | {r['atc'] or '-'} | {'생약' if r['by_name'] and not r['substance'] else '-'} | "
                         f"{'생약' if by_ingredient(r) else '-'} | {', '.join(other)} |")
    lines.append("")
    DOC_PATH.write_text("\n".join(lines), encoding="utf-8")
    if args.upload:
        from utils_s3 import upload_derived
        print("업로드:", upload_derived(DATA_PATH, "herbal_ingredients"))
    print(DATA_PATH, len(herbs), "/", DOC_PATH, "new", len(new))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
