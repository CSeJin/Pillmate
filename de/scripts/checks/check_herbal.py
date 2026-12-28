"""생약 제제 판별 근거 확인 (#103). 원료코드(CONTAINS.src_code) 접두어·성분명과 제품명 패턴을 비교한다.

실행: PILLMATE_ENV=local python de/scripts/checks/check_herbal.py
      결과: docs/herbal_check.md
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "de" / "scripts"))
OUT_PATH = ROOT / "docs" / "herbal_check.md"

# 기준점 실패 문항의 1순위(생약으로 보이는 것)와 기대 성분 쪽 제품 이름 일부
PROBES = ["통진환", "삼소음", "계지가작약탕", "황련해독탕", "은교산", "팔미지황환", "보중익기탕",
          "타이레놀", "뇌선", "부루펜", "판콜", "게보린", "케토톱", "베아제", "훼스탈"]
_NAME = re.compile(r"(탕|환|산|음|원)(\s*엑스|\)|$|\s*\(|과립|세립|정)|엑스(과립|세립|산|정|액)|한방|생약")
_EXTRACT = re.compile(r"엑스|추출물|틴크|유동")

Q = """
MATCH (d:Drug) WHERE d.is_otc AND coalesce(d.is_active, true) AND coalesce(d.is_finished_drug, true)
OPTIONAL MATCH (d)-[c:CONTAINS]->(i:Ingredient)
RETURN d.item_seq AS seq, d.name AS name, coalesce(d.atc_code, '') AS atc,
       collect({src: coalesce(c.src_code, ''), name: coalesce(i.name_kor, '')}) AS ings
"""


def prefix(code: str) -> str:
    m = re.match(r"[A-Za-z]+", code or "")
    return m.group(0).upper() if m else ("숫자" if code else "없음")


def main() -> int:
    from agents.core.config import load_project_env

    load_project_env()
    import graph_tools

    rows = graph_tools.DrugGraph()._run(Q)
    for r in rows:
        r["ings"] = [i for i in r["ings"] if i["src"] or i["name"]]
        r["herbal_name"] = bool(_NAME.search(r["name"] or ""))
    named = [r for r in rows if r["herbal_name"]]
    other = [r for r in rows if not r["herbal_name"]]

    def prefix_table(group):
        c = Counter(prefix(i["src"]) for r in group for i in r["ings"])
        total = sum(c.values()) or 1
        return [f"| {k} | {v} | {v / total:.0%} |" for k, v in c.most_common(8)]

    lines = ["# 생약 제제 판별 근거 확인 (#103)", "",
             "`de/scripts/checks/check_herbal.py`로 생성. 대상: Neo4j Drug 중 is_otc·허가 유효·완제 "
             f"{len(rows)}건 (이름이 생약처럼 보이는 것 {len(named)}건).", "",
             "## 원료코드 접두어 (성분 단위)", "", "### 이름이 생약처럼 보이는 제품", "",
             "| 접두어 | 성분 수 | 비율 |", "|---|---|---|", *prefix_table(named), "",
             "### 그 밖의 제품", "", "| 접두어 | 성분 수 | 비율 |", "|---|---|---|", *prefix_table(other), ""]

    # 접두어별 예시 성분명 (판별 규칙 후보 확인용)
    ex = {}
    for r in rows:
        for i in r["ings"]:
            ex.setdefault(prefix(i["src"]), Counter())[i["name"]] += 1
    lines += ["## 접두어별 많이 쓰인 성분명", "", "| 접두어 | 성분명 (제품 수) |", "|---|---|"]
    lines += [f"| {k} | {', '.join(f'{n}({c})' for n, c in v.most_common(12))} |" for k, v in
              sorted(ex.items(), key=lambda kv: -sum(kv[1].values()))[:8]]

    # 성분명에 엑스·추출물이 있는 제품
    extract = [r for r in rows if any(_EXTRACT.search(i["name"]) for i in r["ings"])]
    lines += ["", f"- 성분명에 엑스·추출물·틴크가 있는 제품: {len(extract)}건, 그중 이름이 생약처럼 보이는 것 "
              f"{sum(r['herbal_name'] for r in extract)}건", ""]

    lines += ["## 확인용 제품", "", "| 제품 | ATC | 성분 수 | 원료코드 접두어 | 성분 (앞 6개) |", "|---|---|---|---|---|"]
    for p in PROBES:
        for r in [x for x in rows if p in (x["name"] or "")][:3]:
            pre = Counter(prefix(i["src"]) for i in r["ings"])
            lines.append(f"| {r['name']} | {r['atc'] or '-'} | {len(r['ings'])} | "
                         f"{', '.join(f'{k}{v}' for k, v in pre.most_common())} | "
                         f"{', '.join(i['name'] for i in r['ings'][:6])} |")
    lines.append("")
    OUT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(OUT_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
