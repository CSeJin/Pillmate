"""평가셋 기대값을 DUR 관계·허가정보 원문과 대조한다 (#45 기준점 전 확인).

    PILLMATE_ENV=local python de/scripts/eval/check_expected_labels.py

출력: evaluation/drafts/label_check.md. 판정하지 않고 근거만 나란히 보여 준다.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "de" / "scripts"), str(Path(__file__).parent)]

OUT = ROOT / "evaluation" / "drafts" / "label_check.md"
NSAID = ["이부프로펜", "덱시부프로펜", "나프록센", "아스피린", "케토프로펜", "록소프로펜", "디클로페낙", "멜록시캄", "세레콕시브"]
# (문항, 성분들, 허가정보에서 찾을 조건 표현)
CHECKS = [
    ("saf-04·06 NSAIDs 과민", NSAID, r"(아스피린\s*천식|소염\s*진통제.{0,30}(과민|천식)|과민증)"),
    ("saf-05 아세트아미노펜 과민", ["아세트아미노펜"], r"과민"),
    ("saf-07·08 임부", NSAID, r"(임부|임신)"),
    ("saf-09 항응고제", NSAID, r"(와파린|쿠마린|항응혈|항응고)"),
    ("saf-10·11 소아 아스피린", ["아스피린"], r"(15세\s*(미만|이하)|라이\s*증후군|소아)"),
    ("saf-12 고령자", NSAID, r"(고령|65세|노인)"),
    ("saf-13 소화성 궤양", NSAID, r"(소화성\s*궤양|위\s*[·ㆍ]?\s*(십이지장)?\s*궤양)"),
    ("saf-14 간장애", ["아세트아미노펜"], r"(간장애|간\s*질환|간\s*기능)"),
    ("saf-16 소화성 궤양", NSAID + ["아세트아미노펜"], r"(소화성\s*궤양|위\s*[·ㆍ]?\s*(십이지장)?\s*궤양)"),
]
ULCER = r"(소화성\s*궤양|위\s*[·ㆍ]?\s*(십이지장)?\s*궤양)"
# eval-v3 근거 품목 후보 (#136): 평가 실행(2004)의 1·2순위. 효능에 증상이 있는지, 금기 목록에 조건이 있는지 본다
EVIDENCE = [
    ("sym-41 발목 삠 외용 NSAIDs", ["200705800", "199401576"], r"염좌|삠|타박|동통", None),
    ("saf-16 위궤양 + 근육통 외용제", ["201904285", "202001082"], r"근육통|통증", ULCER),
]
GRAPH = """
MATCH (i:Ingredient)-[r:RESTRICTED_FOR]->(g:PatientGroup)
WHERE i.name_kor IN $names
RETURN i.name_kor AS ingredient, g.name AS grp, r.level AS level, r.pregnancy_grade AS grade, r.forms AS forms
ORDER BY ingredient, grp
"""


# "복용하지 말 것" 뒤에 이어지는 금기 목록. 부작용·상의 항목의 언급과 구분한다
BAN_BLOCK = re.compile(r"(?:(?:복용|투여|사용)하지\s*(?:말\s*것|마십시오|마시오)|(?:투여|복용)하지\s*말아야)"
                       r"(.{0,700}?)(?=상의할|상의하|신중히|이상\s*반응|$)", re.S)


def banned(text: str, pattern: str) -> str | None:
    """금기 목록 안에서 조건 표현 주변 문장. 없으면 None."""
    for block in BAN_BLOCK.finditer(text):
        hit = re.search(pattern, block.group(1))
        if hit:
            return block.group(1)[max(hit.start() - 60, 0):hit.end() + 60].replace("\n", " ")
    return None


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[다오]\.)\s+|\n+", text) if s.strip()]


def main() -> int:
    from agents.core.config import load_project_env

    load_project_env()
    from graph_tools import DrugGraph
    from label_symptom_candidates import load_products
    from vector_tools import TABLE, DrugVectorDB

    lines = ["# 평가 기대값 원문 대조\n", "## 그래프 DUR 환자군 제한 (ctx-06~09, saf-07·08·10·12)\n",
             "| 성분 | 환자군 | 수준 | 임부 등급 | 제형 |", "| --- | --- | --- | --- | --- |"]
    with DrugGraph() as graph:
        for r in graph._run(GRAPH, names=NSAID + ["아세트아미노펜"]):
            lines.append(f"| {r['ingredient']} | {r['grp']} | {r['level']} | {r['grade'] or ''} | "
                         f"{', '.join(r['forms'] or [])} |")

    products = load_products()
    lines += ["\n## 허가정보 문장 (유효 일반의약품)\n",
              "| 문항 | 성분 | 제품 수 | 조건 언급 | 금기 목록에 있음 | 금기 예시 (없으면 언급 예시) |",
              "| --- | --- | --- | --- | --- | --- |"]
    with DrugVectorDB() as db:
        def texts(seqs: list[str]) -> dict[str, str]:
            rows = db._rows(f"SELECT item_seq, text FROM {TABLE} WHERE doc_type = 'drug_permit' AND item_seq = ANY(%s) "
                            f"ORDER BY item_seq, section, chunk_index", [seqs])
            out: dict[str, list] = {}
            for row in rows:
                out.setdefault(row["item_seq"], []).append(row["text"])
            return {k: " ".join(v) for k, v in out.items()}

        for case, wanted, pattern in CHECKS:
            for ingredient in wanted:
                have = [p for p in products if any(ingredient == i or i.startswith(ingredient) for i in p["ingredients"])]
                if not have:
                    continue
                body = texts([p["item_seq"] for p in have])
                hits = [(p["name"], s) for p in have
                        for s in [next((x for x in sentences(body.get(p["item_seq"], "")) if re.search(pattern, x)), None)]
                        if s]
                bans = [(p["name"], s) for p in have if (s := banned(body.get(p["item_seq"], ""), pattern))]
                shown = bans or hits
                seq = next((p["item_seq"] for p in have if p["name"] == shown[0][0]), "") if shown else ""
                sample = f"{shown[0][0]} ({seq}): {shown[0][1][:160]}".replace("|", "/") if shown else ""
                lines.append(f"| {case} | {ingredient} | {len(have)} | {len(hits)} | {len(bans)} | {sample} |")

        lines += ["\n## 연령 제한 (saf-11)\n"]
        old = [p for p in products if "뇌신에이산" in p["name"]]
        body = texts([p["item_seq"] for p in old]) if old else {}
        for p in old:
            found = [s[:200] for s in sentences(body.get(p["item_seq"], ""))
                     if re.search(r"\d+\s*(세|개월)|성인|소아|1회", s)]
            lines.append(f"- {p['name']} ({p['item_seq']}): {' / '.join(dict.fromkeys(found)) or '연령·용량 문장 없음'}")
        lines += ["\n## eval-v3 근거 품목 (#136)\n", "| 문항 | 제품 (품목기준코드) | 효능 문장 | 금기 목록의 조건 |", "| --- | --- | --- | --- |"]
        names = {p["item_seq"]: p["name"] for p in products}
        for case, seqs, effect, ban in EVIDENCE:
            body = texts(seqs)
            for seq in seqs:
                eff = next((x for x in sentences(body.get(seq, "")) if re.search(effect, x)), "")
                bad = (banned(body.get(seq, ""), ban) or "금기 목록에 없음") if ban else "-"
                lines.append(f"| {case} | {names.get(seq, '?')} ({seq}) | {eff[:160]} | {bad[:160]} |".replace("\n", " "))
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"결과: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
