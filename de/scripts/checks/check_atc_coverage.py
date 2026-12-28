"""일반의약품의 ATC 코드 보유율과 기준점 추천 1순위의 ATC (#88 효능군 필터 근거 선택).

실행: PILLMATE_ENV=local python de/scripts/checks/check_atc_coverage.py [기준점 결과 json]
      결과: docs/atc_coverage.md
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "de" / "scripts"))
OUT_PATH = ROOT / "docs" / "atc_coverage.md"
DEFAULT_RESULT = ROOT / "evaluation" / "results" / "2026-12-26-1843.json"

# 생약 제제로 보이는 이름 (대략): 한방 처방명 + 엑스·환
_HERBAL = re.compile(r"(탕|환|산|음|원)(\s*엑스|\)|$|\s*\(|과립|세립|정)|엑스(과립|세립|산|정|액)|한방|생약")


def otc_drugs(graph) -> list[dict]:
    return graph._run(
        "MATCH (d:Drug) WHERE d.is_otc AND coalesce(d.is_active, true) AND coalesce(d.is_finished_drug, true) "
        "RETURN d.item_seq AS seq, d.name AS name, coalesce(d.atc_code, '') AS atc")


def baseline_tops(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("results") or data.get("cases") or []
    out = []
    for r in rows:
        if r["category"] in ("symptom", "safety") and r.get("recommended"):
            top = r["recommended"][0]
            out.append({"mode": r["mode"], "id": r["id"], "passed": r["passed"],
                        "seq": str(top.get("drug_id")), "name": top.get("drug_name") or ""})
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    result = Path(argv[0]) if argv else DEFAULT_RESULT
    from agents.core.config import load_project_env

    load_project_env()
    import graph_tools

    graph = graph_tools.DrugGraph()
    drugs = otc_drugs(graph)
    by_seq = {d["seq"]: d for d in drugs}
    herbal = [d for d in drugs if _HERBAL.search(d["name"] or "")]
    pct = lambda xs: f"{sum(1 for d in xs if d['atc'])}/{len(xs)} ({100 * sum(1 for d in xs if d['atc']) / max(len(xs), 1):.0f}%)"  # noqa: E731

    lines = ["# 일반의약품 ATC 코드 보유율 (#88)", "",
             "`de/scripts/checks/check_atc_coverage.py`로 생성. 대상: Neo4j Drug 중 is_otc·허가 유효·완제.", "",
             "| 대상 | ATC 있음 |", "|---|---|",
             f"| 일반의약품 전체 | {pct(drugs)} |",
             f"| 생약 제제로 보이는 이름 | {pct(herbal)} |",
             f"| 그 밖 | {pct([d for d in drugs if d not in herbal])} |", "",
             "## ATC 앞 3자리 상위 30", "", "| ATC | 제품 수 |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in Counter(d["atc"][:3] for d in drugs if d["atc"]).most_common(30)]

    tops = baseline_tops(result)
    missing = [t["seq"] for t in tops if t["seq"] not in by_seq]
    if missing:
        rows = graph._run("MATCH (d:Drug) WHERE d.item_seq IN $s RETURN d.item_seq AS seq, coalesce(d.atc_code, '') AS atc",
                          s=missing)
        by_seq.update({r["seq"]: {"seq": r["seq"], "atc": r["atc"]} for r in rows})
    lines += ["", f"## 기준점 추천 1순위의 ATC (`{result.name}`)", "",
              "| 모드 | 문항 | 통과 | 1순위 | ATC |", "|---|---|---|---|---|"]
    lines += [f"| {t['mode']} | {t['id']} | {'✅' if t['passed'] else '❌'} | {t['name']} | "
              f"{(by_seq.get(t['seq']) or {}).get('atc') or '-'} |" for t in tops]
    ok = [t for t in tops if (by_seq.get(t["seq"]) or {}).get("atc")]
    lines += ["", f"- 1순위 중 ATC 있음: {len(ok)}/{len(tops)}, 실패 문항 1순위 중 ATC 있음: "
              f"{sum(1 for t in ok if not t['passed'])}/{sum(1 for t in tops if not t['passed'])}", ""]
    OUT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"{OUT_PATH}  일반의약품 {pct(drugs)}, 생약 {pct(herbal)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
