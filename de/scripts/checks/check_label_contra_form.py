"""
[확인] '복용·투여하지 말 것' 조항의 설명형 문장 처리(label-rules-v7, #138) 전후 병용 주의 간선 변화

목적
  이 조항 아래에는 '아미오다론을 투여중인 환자' 같은 목록과
  '시클로스포린 및 타크로리무스 : … 병용 투여로 신독성이 증가할 수 있다' 같은 설명(클로닉신 등)이 섞여 있다.
  v6까지는 조항 위치만으로 relation=contra·severity=high였다. v7은 설명형을 caution으로, 심각도는 문장 내용으로 정한다.
  같은 silver 입력으로 설명형 처리를 끄고/켜서 그래프 간선(성분 쌍 단위, load_graph.label_caution_rows와 같은 합침)을 비교한다.

출력 (docs/label_contra_form.md)
  관계 바뀐 쌍   contra가 빠지고 caution만 남은 성분 쌍 (심각도 high → moderate 포함)
  제품 목록      그 쌍의 근거 제품 (품목기준코드)
  확인 쌍        클로닉신+타크로리무스(설명형), 이부프로펜+메토트렉세이트(대표 금지), 세인트존스워트+타크로리무스(int-40)

사용법 (de/scripts/checks 에서, etl 업로드와 같은 옵션으로)
  python check_label_contra_form.py --review ../etl/review_top.csv
"""
import argparse
import sys
from pathlib import Path

from loguru import logger

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "etl"))
import etl_label_interaction as E  # noqa: E402

CHECK_PAIRS = [("클로닉신", "타크로리무스"), ("이부프로펜", "메토트렉세이트"), ("세인트존스워트", "타크로리무스")]
SEV = {"moderate": 1, "high": 2}


def run_rules(products, g, index, enabled: bool, args) -> list[dict]:
    saved = E.CONTRA_FORM_ENABLED
    E.CONTRA_FORM_ENABLED = enabled
    try:
        pairs, totals, _, stats = E.extract(products, g, index, args.include_inactive, None)
    finally:
        E.CONTRA_FORM_ENABLED = saved
    rows = E.summarize(pairs, totals, g, args.min_support, args.min_ratio)
    if args.review:
        E.apply_review(rows, args.review)
    logger.info(f"  금지 조항 설명형 → 주의 {stats['금지 조항 설명형 → 주의']:,} / candidate {sum(r['candidate'] for r in rows):,}")
    return rows


def edges(rows: list[dict]) -> dict[tuple, dict]:
    """candidate 행 → 성분 쌍(방향 무관)별 관계 집합·최고 심각도 (load_graph와 같은 합침)"""
    out: dict[tuple, dict] = {}
    for r in rows:
        if not r["candidate"] or r.get("is_class"):        # 계열 행(#142)은 INTERACTS_CAUTION_CLASS로 따로 적재
            continue
        key = tuple(sorted((r["subject_code"], r["partner_code"])))
        e = out.setdefault(key, {"names": (r["subject"], r["partner"]), "relations": set(), "severity": "moderate",
                                 "in_dur": r["in_dur_contra"], "evidence": {}, "item_seqs": []})
        e["relations"].add(r["relation"])
        if SEV[r["severity"]] > SEV[e["severity"]]:
            e["severity"] = r["severity"]
        e["evidence"].setdefault(r["relation"], r["evidence"])
        for s in r["item_seqs"]:
            if s not in e["item_seqs"]:
                e["item_seqs"].append(s)
    return out


def diff_edges(old: dict, new: dict) -> dict[str, list[dict]]:
    out = {"contra → caution": [], "심각도 high → moderate": [], "사라진 쌍": [], "새 쌍": []}
    for k, o in old.items():
        n = new.get(k)
        if n is None:
            out["사라진 쌍"].append({**o, "after": None})
            continue
        if "contra" in o["relations"] and "contra" not in n["relations"]:
            out["contra → caution"].append({**o, "after": n})
            if SEV[n["severity"]] < SEV[o["severity"]]:
                out["심각도 high → moderate"].append({**o, "after": n})
    out["새 쌍"] = [{**n, "after": n} for k, n in new.items() if k not in old]
    return out


def find(edges_: dict, a: str, b: str) -> dict | None:
    for e in edges_.values():
        x, y = e["names"]
        if (a in x and b in y) or (b in x and a in y):
            return e
    return None


def describe(e: dict | None) -> str:
    return "없음" if e is None else f"{'·'.join(sorted(e['relations']))} / {e['severity']}" + (" (DUR 병용금기 있음)" if e["in_dur"] else "")


def write_md(d: dict, old: dict, new: dict, path: str) -> None:
    changed = d["contra → caution"]
    seqs = sorted({s for e in changed for s in e["item_seqs"]})
    lines = ["# '복용하지 말 것' 조항 설명형 문장 처리 전후 (label-rules-v6 → v7, #138)", "",
             "`de/scripts/checks/check_label_contra_form.py` 출력. 같은 silver 입력, 설명형 처리만 다름. 성분 쌍 단위(그래프 간선과 같은 합침).", "",
             "| 구분 | 성분 쌍 |", "|---|---:|",
             f"| v6 간선 | {len(old):,} |", f"| v7 간선 | {len(new):,} |",
             f"| contra 있던 쌍 (v6) | {sum('contra' in e['relations'] for e in old.values()):,} |"]
    for k, rows in d.items():
        lines.append(f"| {k} | {len(rows):,} |")
    lines.append(f"| ↳ DUR 병용금기가 이미 있는 쌍 (판정은 DUR BAN 그대로) | {sum(bool(e['in_dur']) for e in changed):,} |")
    lines.append(f"| 관계 바뀐 쌍의 근거 제품 (품목기준코드, 쌍당 최대 20) | {len(seqs):,} |")
    lines += ["", "## 확인 쌍", "", "| 쌍 | v6 | v7 |", "|---|---|---|"]
    for a, b in CHECK_PAIRS:
        lines.append(f"| {a} + {b} | {describe(find(old, a, b))} | {describe(find(new, a, b))} |")
    lines += ["", "## contra → caution", "", "| 성분 쌍 | 심각도 v6 → v7 | DUR | 근거 (v7) | 제품 |", "|---|---|---|---|---|"]
    for e in sorted(changed, key=lambda e: e["names"]):
        ev = (e["after"]["evidence"].get("caution") or "").replace("|", "／")[:160]
        lines.append(f"| {e['names'][0]} + {e['names'][1]} | {e['severity']} → {e['after']['severity']} | "
                     f"{'O' if e['in_dur'] else ''} | {ev} | {' '.join(e['item_seqs'][:5])} |")
    for k in ("사라진 쌍", "새 쌍"):
        if d[k]:
            lines += ["", f"## {k}", ""] + [f"- {e['names'][0]} + {e['names'][1]} ({describe(e)})" for e in d[k]]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info(f"기록: {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-support", type=int, default=3)
    ap.add_argument("--min-ratio", type=float, default=0.2)
    ap.add_argument("--include-inactive", action="store_true")
    ap.add_argument("--review", help="검수 파일 (etl --upload 때와 같게)")
    ap.add_argument("--out", default=str(HERE.parents[2] / "docs" / "label_contra_form.md"))
    args = ap.parse_args()

    products, g, index = E.load_inputs()
    logger.info("③ v6 (조항 위치로 contra)")
    old = edges(run_rules(products, g, index, False, args))
    logger.info(f"③ 현재 규칙 ({E.RULE_VERSION})")
    new = edges(run_rules(products, g, index, True, args))
    d = diff_edges(old, new)
    for k, rows in d.items():
        logger.info(f"  {k}: {len(rows):,}쌍")
    for a, b in CHECK_PAIRS:
        logger.info(f"  확인 {a}+{b}: {describe(find(old, a, b))} → {describe(find(new, a, b))}")
    write_md(d, old, new, args.out)


if __name__ == "__main__":
    main()
