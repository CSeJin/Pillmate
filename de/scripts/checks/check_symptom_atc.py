"""증상 효능군 묶음 안의 ATC 하위군 분포 점검 (#132). 묶음(data/symptom_atc.json)이 넓어 1순위가 같은 묶음의
다른 하위군으로 가는 문항(llm 1646 sym-15·18·24·39·41)의 기대 성분 제품과 1순위 제품의 ATC를 비교하고,
나눌 묶음 안의 ATC 5자리별 제품 수·대표 성분을 본다. 결과로 묶음을 나눈다(판단은 표가 한다).

실행: PILLMATE_ENV=local python de/scripts/checks/check_symptom_atc.py
      결과: docs/symptom_atc_subgroups.md
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "de" / "scripts"))
DOC_PATH = ROOT / "docs" / "symptom_atc_subgroups.md"
EVAL_PATH = ROOT / "evaluation" / "eval-v2.json"

CASES = ["sym-15", "sym-18", "sym-24", "sym-39", "sym-41"]
# llm 1646의 1순위 (이름 앞부분)
TOP1 = {"sym-15": "페스내추럴비강분무액", "sym-18": "리포직점안겔", "sym-24": "잇티플란트페이스트",
        "sym-39": "루미파이점안액", "sym-41": "동의고카타플라스마"}
GROUPS = ["eye", "mouth", "nose", "pain", "fever", "cough"]   # 하위군을 볼 묶음
SUB_LEN = 5   # ATC 하위군 자리수 (S01GA, A01AD ...)

Q = """
MATCH (d:Drug) WHERE d.is_otc AND coalesce(d.is_active, true) AND coalesce(d.is_finished_drug, true)
  AND NOT d.name CONTAINS '수출용'
OPTIONAL MATCH (d)-[:CONTAINS]->(i:Ingredient)
RETURN d.item_seq AS seq, d.name AS name, coalesce(d.atc_code, '') AS atc,
       collect(DISTINCT coalesce(i.name_kor, '')) AS ings
"""


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def has_ing(row: dict, targets: list[str]) -> bool:
    ings = [norm(i) for i in row["ings"]]
    return any(norm(t) in i for t in targets for i in ings)


def main() -> int:
    from agents.core.config import load_project_env
    from agents.pipeline import efficacy_filter as ef
    load_project_env()
    import graph_tools

    rows = graph_tools.DrugGraph()._run(Q)
    for r in rows:
        r["ings"] = [i for i in r["ings"] if i]
        r["atc"], r["guess"] = ef.fill_atc(str(r["seq"]), r["atc"])
    groups = {g["id"]: g for g in json.loads((ROOT / "data" / "symptom_atc.json").read_text(encoding="utf-8"))["groups"]}
    cases = {c["id"]: c for c in json.loads(EVAL_PATH.read_text(encoding="utf-8"))["cases"]}

    out = ["# 증상 효능군 묶음 안의 ATC 하위군 (#132)", "",
           f"`de/scripts/checks/check_symptom_atc.py`로 생성. 대상: Neo4j 일반의약품(허가 유효·완제·수출용 제외) {len(rows)}건, "
           "ATC 없으면 data/atc_inferred.json 추정값.", "",
           "## 실패 문항: 기대 성분 제품 vs 1순위", ""]
    for cid in CASES:
        c = cases[cid]
        targets = c["expect"].get("top_ingredient_any", [])
        tgt = [r for r in rows if has_ing(r, targets)]
        sub = Counter(r["atc"][:SUB_LEN] or "-" for r in tgt)
        top = [r for r in rows if norm(r["name"]).startswith(norm(TOP1[cid]))][:3]
        out += [f"### {cid} — {c['messages'][0]}", "",
                f"- 기대 성분: {', '.join(targets)}",
                f"- 기대 성분 제품 {len(tgt)}개의 ATC {SUB_LEN}자리: " + ", ".join(f"{k}({v})" for k, v in sub.most_common(12)),
                "- 1순위: " + "; ".join(f"{r['name']} {r['atc'] or '-'}{'(추정)' if r['guess'] else ''} [{', '.join(r['ings'][:4])}]" for r in top),
                ""]
    out += ["## 묶음 안의 하위군", ""]
    for gid in GROUPS:
        g = groups[gid]
        inside = [r for r in rows if r["atc"] and r["atc"].upper().startswith(tuple(g["atc"]))]
        by = defaultdict(list)
        for r in inside:
            by[r["atc"][:SUB_LEN]].append(r)
        out += [f"### {gid} {g['atc']} — 제품 {len(inside)}개", "", f"match: `{g['match']}`", "",
                "| ATC 5자리 | 제품 수 | 대표 성분 (상위 5) |", "|---|---|---|"]
        for k, rs in sorted(by.items(), key=lambda x: -len(x[1])):
            ing = Counter(i for r in rs for i in r["ings"]).most_common(5)
            out.append(f"| {k} | {len(rs)} | {', '.join(f'{i}({n})' for i, n in ing)} |")
        out.append("")
    DOC_PATH.write_text("\n".join(out), encoding="utf-8")
    print(DOC_PATH, len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
