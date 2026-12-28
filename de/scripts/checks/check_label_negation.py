"""
[확인] 부정문 규칙(label-rules-v6, #137) 전후로 병용 주의(INTERACTS_CAUTION) candidate가 어떻게 바뀌는지

목적
  '…AUC에 영향은 없었다', '변화가 없었다', '유의한 차이가 없었다'처럼 상호작용이 '없다'는 문장이
  v5에서는 근거로 잡혀 병용 주의로 적재됐다 (예: 아픽사반 + 파모티딘).
  같은 silver 입력으로 v5 부정 규칙과 현재 규칙을 각각 돌려, 빠지는 candidate 쌍을 센다.

분류
  근거 전부 부정문   v6에서 쌍 자체가 사라짐 (그 쌍의 근거 문장이 모두 '없다'형 부정문)
  기준 미달         쌍은 남지만 부정문 근거가 빠져 지지 수·비율이 candidate 기준 아래로
  (새로 생긴 candidate가 있으면 규칙 오류 → 따로 표시)

사용법 (de/scripts/checks 에서, etl 업로드와 같은 옵션으로)
  python check_label_negation.py --review ../etl/review_top.csv
  python check_label_negation.py --review ../etl/review_top.csv --out ../../../docs/label_negation.md
"""
import argparse
import sys
from pathlib import Path

from loguru import logger

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "etl"))
import etl_label_interaction as E  # noqa: E402

CHECK_PAIRS = [("아픽사반", "파모티딘")]          # 완료 기준으로 꼭 확인할 쌍


def run_rules(products, g, index, v6: bool, args) -> list[dict]:
    """v6 부정 규칙만 켜고 꺼서 추출 → candidate 판정 (검수 X 반영). 나머지 규칙은 현재 코드 그대로"""
    saved = E.V6_ENABLED
    E.V6_ENABLED = v6
    try:
        pairs, totals, _, stats = E.extract(products, g, index, args.include_inactive, None)
    finally:
        E.V6_ENABLED = saved
    rows = E.summarize(pairs, totals, g, args.min_support, args.min_ratio)
    if args.review:
        E.apply_review(rows, args.review)
    logger.info(f"  부정문으로 제외한 언급 {stats['부정문으로 제외한 언급']:,} / candidate {sum(r['candidate'] for r in rows):,}")
    return rows


def diff_candidates(old_rows: list[dict], new_rows: list[dict]) -> dict[str, list[dict]]:
    """v5 → v6 candidate 변화. 키는 (주어, 상대, 관계)"""
    key = lambda r: (r["subject_code"], r["partner_code"], r["relation"])  # noqa: E731
    new = {key(r): r for r in new_rows}
    out = {"근거 전부 부정문": [], "기준 미달": [], "새 candidate": []}
    old_cand = set()
    for r in old_rows:
        if not r["candidate"]:
            continue
        old_cand.add(key(r))
        n = new.get(key(r))
        if n is None:
            out["근거 전부 부정문"].append({**r, "support_v6": 0})
        elif not n["candidate"]:
            out["기준 미달"].append({**r, "support_v6": n["support"]})
    out["새 candidate"] = [r for k, r in new.items() if r["candidate"] and k not in old_cand]
    return out


def unordered(rows: list[dict]) -> set:
    return {tuple(sorted((r["subject_code"], r["partner_code"]))) for r in rows}


def write_md(d: dict[str, list[dict]], n_old: int, n_new: int, path: str) -> None:
    lines = ["# 부정문 규칙 전후 병용 주의 candidate (label-rules-v5 → v6, #137)", "",
             "`de/scripts/checks/check_label_negation.py` 출력. 같은 silver 입력, 부정 규칙만 다름.", "",
             "| 구분 | 행 (방향별) | 성분 쌍 (방향 무관) |", "|---|---:|---:|",
             f"| v5 candidate | {n_old:,} | |", f"| v6 candidate | {n_new:,} | |"]
    for k, rows in d.items():
        lines.append(f"| {k} | {len(rows):,} | {len(unordered(rows)):,} |")
    for k in ("근거 전부 부정문", "기준 미달", "새 candidate"):
        rows = d[k]
        if not rows:
            continue
        lines += ["", f"## {k}", "", "| 주어 | 상대 | 관계 | 지지 v5 → v6 | 근거 (v5) |", "|---|---|---|---|---|"]
        for r in sorted(rows, key=lambda r: (r["subject"], r["partner"])):
            ev = (r["evidence"] or "").replace("|", "／")[:160]
            lines.append(f"| {r['subject']} | {r['partner']} | {r['relation']} | {r['support']} → {r.get('support_v6', r['support'])} | {ev} |")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info(f"기록: {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-support", type=int, default=3)
    ap.add_argument("--min-ratio", type=float, default=0.2)
    ap.add_argument("--include-inactive", action="store_true")
    ap.add_argument("--review", help="검수 파일 (etl --upload 때와 같게)")
    ap.add_argument("--out", default=str(HERE.parents[2] / "docs" / "label_negation.md"))
    args = ap.parse_args()

    products, g, index = E.load_inputs()
    logger.info("③ v5 부정 규칙")
    old = run_rules(products, g, index, False, args)
    logger.info(f"③ 현재 부정 규칙 ({E.RULE_VERSION})")
    new = run_rules(products, g, index, True, args)
    d = diff_candidates(old, new)
    for k, rows in d.items():
        logger.info(f"  {k}: 행 {len(rows):,} / 쌍 {len(unordered(rows)):,}")
    new_cand = {(r["subject"], r["partner"]) for r in new if r["candidate"]}
    for a, b in CHECK_PAIRS:
        hit = [p for p in new_cand if (a in p[0] and b in p[1]) or (b in p[0] and a in p[1])]
        logger.info(f"  확인 {a}+{b}: v6 candidate {'남음 ' + str(hit) if hit else '없음'}")
    write_md(d, sum(r["candidate"] for r in old), sum(r["candidate"] for r in new), args.out)


if __name__ == "__main__":
    main()
