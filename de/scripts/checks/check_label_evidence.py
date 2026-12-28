"""
[확인] 병용 주의 근거 문장 선택(label-rules-v8, #139) 전후 비교

목적
  v7까지는 쌍마다 '가장 많이 나온 문장'을 근거로 골라, 소염진통제 + 아스피린에
  '아스피린과의 병용이 … 위험을 감소시킬 수 있다는 일관된 증거는 없다'(주의 내용이 아닌 공통 문장)가 붙었다.
  v8은 주장 없는 문장을 뒤로 하고 결과·위험 표현 → 주어 성분(또는 '이 약') → 횟수 순으로 고른다.
  같은 silver 입력으로 선택 규칙만 끄고/켜서
    ① 판정 열(관계·심각도·효과·지지 수·candidate)이 모두 같은지 (판정 변화 0)
    ② 근거가 바뀐 candidate 행 수
    ③ 대표 조합 10개(아래 PAIRS)의 근거 전후
  를 docs/label_evidence.md에 기록한다.

사용법 (de/scripts/checks 에서, etl 업로드와 같은 옵션으로)
  python check_label_evidence.py --review ../etl/review_top.csv
"""
import argparse
import sys
from pathlib import Path

from loguru import logger

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "etl"))
import etl_label_interaction as E  # noqa: E402

# 대표 조합: 소염진통제 + 아스피린(이슈 대상) + 평가셋 병용 주의 문항(int-05·06·24·25·27·37)
PAIRS = [("멜록시캄", "아스피린"), ("아세클로페낙", "아스피린"), ("덱시부프로펜", "아스피린"), ("클로닉신", "아스피린"),
         ("이부프로펜", "아스피린"), ("세레콕시브", "아스피린"), ("이부프로펜", "와파린"), ("아세트아미노펜", "와파린"),
         ("클로닉신", "타크로리무스"), ("플루코나졸", "로라타딘")]
JUDGMENT = ["relation", "severity", "effects", "support", "total", "combo_named", "candidate", "reviewed", "in_dur_contra"]


def run_rules(products, g, index, ranking: bool, args) -> list[dict]:
    saved = E.EVIDENCE_RANKING
    E.EVIDENCE_RANKING = ranking
    try:
        pairs, totals, _, _ = E.extract(products, g, index, args.include_inactive, None)
        rows = E.summarize(pairs, totals, g, args.min_support, args.min_ratio)
    finally:
        E.EVIDENCE_RANKING = saved
    if args.review:
        E.apply_review(rows, args.review)
    return rows


def key(r: dict) -> tuple:
    return (r["subject_code"], r["partner_code"], r["relation"])


def compare(old_rows: list[dict], new_rows: list[dict]) -> dict:
    old = {key(r): r for r in old_rows}
    new = {key(r): r for r in new_rows}
    judgment_diff = [k for k in old.keys() | new.keys()
                     if k not in old or k not in new or any(old[k][f] != new[k][f] for f in JUDGMENT)]
    changed = [(old[k], new[k]) for k in old if k in new and new[k]["candidate"] and old[k]["evidence"] != new[k]["evidence"]]
    return {"judgment_diff": judgment_diff, "changed": changed,
            "candidates": sum(r["candidate"] for r in new_rows),
            "no_claim_old": sum(bool(r["candidate"] and E.NO_CLAIM_RE.search(r["evidence"])) for r in old_rows),
            "no_claim_new": sum(bool(r["candidate"] and E.NO_CLAIM_RE.search(r["evidence"])) for r in new_rows)}


def shown_evidence(rows: list[dict], a: str, b: str) -> tuple[str, str] | None:
    """그래프에 표시될 첫 근거 (load_graph.label_caution_rows와 같게: 두 방향 candidate 행 중 evidence_rank 큰 것,
    같으면 읽은 순서 = 지지 수 많은 행). → (어느 성분 문서, 문장)"""
    cand = [(i, r) for i, r in enumerate(rows) if r["candidate"] and r["evidence"]
            and ((a in r["subject"] and b in r["partner"]) or (b in r["subject"] and a in r["partner"]))]
    if not cand:
        return None
    _, r = min(cand, key=lambda x: (-int(x[1].get("evidence_rank") or 0), x[0]))
    return r["subject"], r["evidence"]


def write_md(c: dict, old_rows: list[dict], new_rows: list[dict], path: str) -> None:
    cell = lambda t: (t or "").replace("|", "／")[:180]  # noqa: E731
    lines = ["# 병용 주의 근거 문장 선택 전후 (label-rules-v7 → v8, #139)", "",
             "`de/scripts/checks/check_label_evidence.py` 출력. 같은 silver 입력, 근거 선택 규칙만 다름.", "",
             "| 구분 | 행 |", "|---|---:|",
             f"| candidate 행 | {c['candidates']:,} |",
             f"| 판정 열이 다른 행 ({', '.join(JUDGMENT)}) | {len(c['judgment_diff']):,} |",
             f"| 근거가 바뀐 candidate 행 | {len(c['changed']):,} |",
             f"| 주장 없는 문장('증거는 없다' 등)이 근거인 candidate 행 v7 → v8 | {c['no_claim_old']:,} → {c['no_claim_new']:,} |",
             "", "## 대표 조합 (그래프에 표시되는 첫 근거)", "", "| 조합 | 근거 v7 (문서) | 근거 v8 (문서) |", "|---|---|---|"]
    for a, b in PAIRS:
        o, n = shown_evidence(old_rows, a, b), shown_evidence(new_rows, a, b)
        if n is None:
            lines.append(f"| {a} + {b} | (candidate 없음) | |")
            continue
        same = " (같음)" if o == n else ""
        lines.append(f"| {a} + {b} | {cell(o[1]) if o else ''} ({o[0] if o else ''}) | {cell(n[1])} ({n[0]}){same} |")
    lines += ["", "## 근거가 바뀐 행 (지지 수 상위 40)", "", "| 주어 → 상대 | 근거 v7 | 근거 v8 |", "|---|---|---|"]
    for o, n in sorted(c["changed"], key=lambda x: -int(x[1]["support"] or 0))[:40]:
        lines.append(f"| {n['subject']} → {n['partner']} | {cell(o['evidence'])} | {cell(n['evidence'])} |")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info(f"기록: {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-support", type=int, default=3)
    ap.add_argument("--min-ratio", type=float, default=0.2)
    ap.add_argument("--include-inactive", action="store_true")
    ap.add_argument("--review", help="검수 파일 (etl --upload 때와 같게)")
    ap.add_argument("--out", default=str(HERE.parents[2] / "docs" / "label_evidence.md"))
    args = ap.parse_args()

    products, g, index = E.load_inputs()
    logger.info("③ v7 근거 선택 (가장 많이 나온 문장)")
    old = run_rules(products, g, index, False, args)
    logger.info(f"③ 현재 규칙 ({E.RULE_VERSION})")
    new = run_rules(products, g, index, True, args)
    c = compare(old, new)
    logger.info(f"  판정 열이 다른 행 {len(c['judgment_diff']):,} (0이어야 함) / 근거 바뀐 candidate 행 {len(c['changed']):,} "
                f"/ 주장 없는 근거 {c['no_claim_old']:,} → {c['no_claim_new']:,}")
    write_md(c, old, new, args.out)
    if c["judgment_diff"]:
        logger.error(f"  판정 변화: {c['judgment_diff'][:10]}")
        sys.exit(1)


if __name__ == "__main__":
    main()
