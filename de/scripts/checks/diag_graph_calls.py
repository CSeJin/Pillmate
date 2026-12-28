"""그래프 질의가 어디서 몇 번 나가는지 (#90): rules 모드로 문항을 돌리며 DrugGraph._run을 질의·호출 위치별로 센다.

실행: PILLMATE_ENV=local python de/scripts/checks/diag_graph_calls.py [문항 id,...]
      기본 문항: 증상·안전 범주 전체. 결과: docs/graph_calls.md
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "de" / "scripts"))
OUT_PATH = ROOT / "docs" / "graph_calls.md"


def _caller(stack) -> tuple[str, str]:
    """(가장 바깥 graph_tools 공개 메서드, 가장 안쪽 agents 함수)"""
    tool, agent = "?", "?"
    for fr in stack:   # 바깥 → 안쪽 순서
        path = fr.filename.replace("\\", "/")
        if path.endswith("graph_tools.py") and not fr.name.startswith("_") and tool == "?":
            tool = fr.name
        if "/agents/" in path and "/integrations/graph_client.py" not in path:
            agent = f"{Path(path).stem}.{fr.name}"
    return tool, agent


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    from agents.core.config import load_project_env

    load_project_env()
    from agents.integrations.de_import import load_de_module
    from evaluation import run as R
    from evaluation.schema import migrate_case

    G = load_de_module("graph_tools")
    names = {v: k for k, v in vars(G).items() if k.startswith("Q_") and isinstance(v, str)}
    by_query, by_tool, by_agent, by_case = Counter(), Counter(), Counter(), Counter()
    ms = defaultdict(float)
    current = {"id": ""}
    original = G.DrugGraph._run

    def counted(self, query, **params):
        t0 = time.perf_counter()
        try:
            return original(self, query, **params)
        finally:
            q = names.get(query, "기타 질의")
            tool, agent = _caller(traceback.extract_stack()[:-1])
            by_query[q] += 1
            by_tool[tool] += 1
            by_agent[agent] += 1
            by_case[current["id"]] += 1
            ms[q] += (time.perf_counter() - t0) * 1000

    G.DrugGraph._run = counted
    spec = json.loads(R.CASES_PATH.read_text(encoding="utf-8"))
    cases = [migrate_case(c) for c in spec["cases"]]
    wanted = {x.strip() for x in argv[0].split(",")} if argv else None
    cases = [c for c in cases if (c["id"] in wanted if wanted else c["category"] in ("symptom", "safety"))]
    R.attach_qrels(cases, R.qrels_path(R.CASES_PATH))
    catalog = R.make_ingredient_lookup()
    timings = R.Timings()
    with R.env(R.MODES["rules"]):
        for case in cases:
            current["id"] = case["id"]
            R.run_case(case, "rules", timings, catalog)
    G.DrugGraph._run = original

    total = sum(by_query.values())
    n = max(len(cases), 1)

    def table(title, counter, extra=None):
        out = ["", f"## {title}", "", "| 항목 | 호출 | 비중 | 문항당 |" + (" 시간 |" if extra else ""),
               "| --- | --- | --- | --- |" + (" --- |" if extra else "")]
        for k, v in counter.most_common(15):
            out.append(f"| {k} | {v:,} | {v / max(total, 1):.0%} | {v / n:.1f} |"
                       + (f" {extra[k] / 1000:.1f}s |" if extra else ""))
        return out

    lines = ["# 그래프 질의 호출 위치 (#90)", "", f"rules 모드 {len(cases)}문항 · 그래프 질의 {total:,}회 (문항당 {total / n:.1f})"]
    lines += table("질의별", by_query, ms)
    lines += table("graph_tools 메서드별", by_tool)
    lines += table("호출한 agents 함수별 (가장 안쪽)", by_agent)
    lines += table("문항별 (많은 순)", by_case)
    OUT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\n→ {OUT_PATH}")


if __name__ == "__main__":
    main()
