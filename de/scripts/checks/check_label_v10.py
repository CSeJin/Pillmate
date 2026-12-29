"""
[확인] label-rules-v10 (#144) 전후 비교

v10에서 바뀐 규칙 (같은 silver 입력으로 V10_ENABLED만 끄고/켬)
  ① 주장 없는 문장을 부정으로: '일관된 증거는 없다'(#139 주장 없는 근거), '함께 처방되었던 약물', '투여량 조절은 필요하지 않다',
     '평가 분석되지 않았다' (#142 계열 오탐)
  ② 중대한 결과 표현을 high로: 근육병증·횡문근융해·QT(c) 연장·토르사드·세로토닌 증후군·생명을 위협·발작 역치 (#138에서 넘어옴)
  ③ '섭취하지 않는다'를 금지 표현으로 (#138에서 넘어옴)
기록 (docs/label_v10.md): candidate 행 증감(직접·계열), 바뀐 종류별 행 수, 대표 조합 전후, 주장 없는 근거 행 수

  --rules v11: v10 → v11 (표본 검수 X 원인: 놓친 부정, 자기 자신 관계, 약이 아닌 말). --sample을 주면 검수 표본의
  O/X 쌍 중 v11에서 candidate가 아니게 된 수를 함께 기록 (X가 빠지고 O는 남아야 함)

사용법 (de/scripts/checks 에서, etl 업로드와 같은 옵션으로)
  python check_label_v10.py --review ../etl/review_top.csv
  python check_label_v10.py --rules v11 --review ../etl/review_top.csv --sample ../etl/review_sample.csv
"""
import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

from loguru import logger

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "etl"))
import etl_label_interaction as E  # noqa: E402

PAIRS = [("심바스타틴", "아미오다론"), ("심바스타틴", "딜티아젬"), ("포사코나졸", "퀴니딘"), ("에스시탈로프람", "트라마돌"),
         ("아세클로페낙", "아스피린"), ("클로닉신", "아스피린"), ("멜록시캄", "아스피린"), ("몬테루카스트", "NSAIDs"),
         ("플루코나졸", "이뇨제"), ("토피라메이트", "중추신경억제제"), ("타크로리무스", "세인트존스워트"), ("이부프로펜", "와파린")]


FLAGS = {"v10": "V10_ENABLED", "v11": "V11_ENABLED"}


def run_rules(products, g, index, on: bool, args) -> list[dict]:
    flag = FLAGS[getattr(args, "rules", "v10")]
    saved = getattr(E, flag)
    setattr(E, flag, on)
    try:
        pairs, totals, _, _ = E.extract(products, g, index, args.include_inactive, None)
        rows = E.summarize(pairs, totals, g, args.min_support, args.min_ratio)
    finally:
        setattr(E, flag, saved)
    if args.review:
        E.apply_review(rows, args.review)
    return rows


def key(r: dict) -> tuple:
    return (r["subject_code"], r["partner_code"], r["relation"])


def compare(old_rows: list[dict], new_rows: list[dict]) -> dict:
    old = {key(r): r for r in old_rows}
    new = {key(r): r for r in new_rows}
    kinds: dict[str, list] = {k: [] for k in ("candidate 해제", "새 candidate", "심각도 moderate → high", "심각도 high → moderate",
                                              "지지 수 줄어듦 (candidate 유지)")}
    for k in old.keys() | new.keys():
        o, n = old.get(k), new.get(k)
        oc, nc = bool(o and o["candidate"]), bool(n and n["candidate"])
        if oc and not nc:
            kinds["candidate 해제"].append((o, n))
        elif nc and not oc:
            kinds["새 candidate"].append((o, n))
        elif oc and nc:
            if o["severity"] == "moderate" and n["severity"] == "high":
                kinds["심각도 moderate → high"].append((o, n))
            elif o["severity"] == "high" and n["severity"] == "moderate":
                kinds["심각도 high → moderate"].append((o, n))
            elif int(n["support"] or 0) < int(o["support"] or 0):
                kinds["지지 수 줄어듦 (candidate 유지)"].append((o, n))
    count = lambda rows: Counter("계열" if r.get("is_class") else "직접" for r in rows if r["candidate"])  # noqa: E731
    no_claim = lambda rows: sum(bool(r["candidate"] and E.NO_CLAIM_RE.search(r["evidence"])) for r in rows)  # noqa: E731
    return {"kinds": kinds, "old": count(old_rows), "new": count(new_rows),
            "no_claim_old": no_claim(old_rows), "no_claim_new": no_claim(new_rows)}


def find(rows: list[dict], a: str, b: str) -> list[dict]:
    return [r for r in rows if r["candidate"] and ((r["subject"].startswith(a) and r["partner"].startswith(b))
                                                   or (r["subject"].startswith(b) and r["partner"].startswith(a)))]


def describe(rows: list[dict]) -> str:
    if not rows:
        return "(candidate 없음)"
    return " / ".join(sorted({f"{r['relation']}·{r['severity']}·지지 {r['support']}" for r in rows}))


def sample_effect(new_rows: list[dict], sample_path: str) -> dict:
    """검수 표본의 판정별(O/X) 쌍이 새 규칙에서 candidate로 남았는지"""
    cand = {tuple(sorted((r["subject_code"], r["partner_code"]))) for r in new_rows if r["candidate"]}
    out = {"O": [0, 0], "X": [0, 0], "lost_o": []}
    with open(sample_path, encoding="utf-8-sig") as f:
        for d in csv.DictReader(f):
            v = (d.get("review") or "").strip().upper() or (d.get("claude") or "").strip().upper()
            if v not in ("O", "X"):
                continue
            kept = tuple(sorted((d["subject_code"], d["partner_code"]))) in cand
            out[v][0 if kept else 1] += 1
            if v == "O" and not kept:
                out["lost_o"].append(f"{d['subject']} → {d['partner']}")
    return out


def write_md(c: dict, old_rows, new_rows, path: Path, rules: str = "v10", effect: dict | None = None) -> None:
    cell = lambda t: (t or "").replace("|", "／")[:140]  # noqa: E731
    before = "v9" if rules == "v10" else "v10"
    lines = [f"# label-rules-{before} → {E.RULE_VERSION if rules == 'v11' else 'label-rules-v10'} 전후 (#144)", "",
             f"`de/scripts/checks/check_label_v10.py --rules {rules}` 출력. 같은 silver 입력, {rules} 규칙만 끄고/켬.", "",
             f"| 구분 | {before} | {rules} |", "|---|---:|---:|",
             f"| candidate 직접 | {c['old']['직접']:,} | {c['new']['직접']:,} |",
             f"| candidate 계열 | {c['old']['계열']:,} | {c['new']['계열']:,} |",
             f"| 주장 없는 문장이 근거인 candidate | {c['no_claim_old']:,} | {c['no_claim_new']:,} |", "",
             "| 바뀐 종류 | 직접 | 계열 |", "|---|---:|---:|"]
    for k, v in c["kinds"].items():
        n_cls = sum(bool((o or n).get("is_class")) for o, n in v)
        lines.append(f"| {k} | {len(v) - n_cls:,} | {n_cls:,} |")
    if effect:
        lines += ["", "## 검수 표본에 미친 영향", "", "| 표본 판정 | candidate 유지 | candidate 아님 |", "|---|---:|---:|",
                  f"| O (맞는 관계) | {effect['O'][0]} | {effect['O'][1]} |",
                  f"| X (틀린 관계) | {effect['X'][0]} | {effect['X'][1]} |"]
        if effect["lost_o"]:
            lines.append("\n빠진 O: " + ", ".join(effect["lost_o"]))
    lines += ["", "## 대표 조합", "", f"| 조합 | {before} | {rules} |", "|---|---|---|"]
    for a, b in PAIRS:
        lines.append(f"| {a} + {b} | {describe(find(old_rows, a, b))} | {describe(find(new_rows, a, b))} |")
    for k in ("candidate 해제", "심각도 moderate → high"):
        rows = sorted(c["kinds"][k], key=lambda x: -int((x[0] or x[1])["support"] or 0))[:25]
        lines += ["", f"## {k} (지지 수 상위 25)", "", f"| 주어 → 상대 | 관계 | 지지 {before} → {rules} | {before} 근거 |", "|---|---|---|---|"]
        for o, n in rows:
            r = o or n
            lines.append(f"| {r['subject']} → {r['partner']} | {r['relation']} | {(o or {}).get('support', '')} → "
                         f"{(n or {}).get('support', '')} | {cell(r['evidence'])} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info(f"기록: {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-support", type=int, default=3)
    ap.add_argument("--min-ratio", type=float, default=0.2)
    ap.add_argument("--include-inactive", action="store_true")
    ap.add_argument("--review", help="검수 파일 (etl --upload 때와 같게)")
    ap.add_argument("--rules", choices=list(FLAGS), default="v10", help="비교할 규칙 (v10: v9 → v10, v11: v10 → v11)")
    ap.add_argument("--sample", help="검수 표본 (review_sample.csv): O/X 쌍이 새 규칙에서 남는지")
    ap.add_argument("--out")
    args = ap.parse_args()
    args.out = args.out or str(HERE.parents[2] / "docs" / f"label_{args.rules}.md")
    products, g, index = E.load_inputs()
    logger.info(f"③ {args.rules} 끔")
    old = run_rules(products, g, index, False, args)
    logger.info(f"③ {E.RULE_VERSION}")
    new = run_rules(products, g, index, True, args)
    c = compare(old, new)
    logger.info("  " + ", ".join(f"{k} {len(v):,}" for k, v in c["kinds"].items()))
    effect = sample_effect(new, args.sample) if args.sample else None
    if effect:
        logger.info(f"  표본 O 유지 {effect['O'][0]} / 빠짐 {effect['O'][1]}, X 유지 {effect['X'][0]} / 빠짐 {effect['X'][1]}")
    write_md(c, old, new, Path(args.out), args.rules, effect)


if __name__ == "__main__":
    main()
