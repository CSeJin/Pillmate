"""
[검수] 병용 관계 구간별 표본 추출과 정밀도 추정 (#144)

  sample: etl CSV(label_interactions_review.csv)의 candidate 중 검수 안 된 행을 지지 수 구간별로 무작위 추출 (시드 고정)
          직접 성분 관계 5구간 × 20, 계열 간선(판정에 쓰는 계열·consult 제외) 2구간 × 20
          → review_sample.csv (claude·claude_reason = 1차 판정, review = 사람 확인. 비우면 1차 판정을 따름)
  score : 검수한 review_sample.csv → 구간별 정밀도와 Wilson 95% 신뢰구간 → docs/label_precision.md
          판정 O = 근거 문장이 두 약(또는 약과 계열)의 병용 주의를 말함, X = 아님

사용법 (de/scripts/checks 에서)
  python label_precision.py sample --csv ../etl/label_interactions_review.csv --out ../etl/review_sample.csv
  python label_precision.py score --sample ../etl/review_sample.csv
"""
import argparse
import csv
import json
import math
import random
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SEED = 144
PER_BIN = 20
DIRECT_BINS = [("복합제 근거 (지지 0)", 0, 0), ("1–2", 1, 2), ("3–9", 3, 9), ("10–49", 10, 49), ("50 이상", 50, 10 ** 9)]
CLASS_BINS = [("계열 1–9", 1, 9), ("계열 10 이상", 10, 10 ** 9)]
FIELDS = ["no", "bin", "kind", "claude", "claude_reason", "review", "subject", "partner", "relation", "severity", "support",
          "total", "otc", "rx", "effects", "evidence", "evidence_seq", "subject_code", "partner_code"]


def judged_classes() -> set[str]:
    d = json.loads((ROOT / "data" / "drug_classes.json").read_text(encoding="utf-8"))
    return {c["name"] for c in d["classes"] if c.get("judge", True)}


def bin_of(support: int, bins) -> str | None:
    return next((name for name, lo, hi in bins if lo <= support <= hi), None)


def sample(rows: list[dict], judge: set[str], per_bin: int = PER_BIN, seed: int = SEED) -> list[dict]:
    """검수 안 된 candidate만. 같은 성분 쌍(방향 무관)은 한 번만. 구간마다 per_bin개 (모자라면 전부)"""
    pools: dict[str, list] = defaultdict(list)
    seen = set()
    for r in rows:
        if r.get("candidate") != "True" or r.get("reviewed") == "O" or not r.get("evidence"):
            continue
        is_cls = r.get("is_class") == "True"
        if is_cls and (r["partner"] not in judge or r["relation"] == "consult"):
            continue
        pair = (r["subject_code"], r["partner_code"]) if is_cls else tuple(sorted((r["subject_code"], r["partner_code"])))
        if pair in seen:
            continue
        seen.add(pair)
        b = bin_of(int(r["support"] or 0), CLASS_BINS if is_cls else DIRECT_BINS)
        if b:
            pools[b].append(r)
    rng = random.Random(seed)
    out = []
    for name, _, _ in DIRECT_BINS + CLASS_BINS:
        pool = sorted(pools.get(name, []), key=lambda r: (r["subject_code"], r["partner_code"], r["relation"]))
        for r in rng.sample(pool, min(per_bin, len(pool))):
            out.append({**{k: r.get(k, "") for k in FIELDS}, "no": len(out), "bin": name,
                        "kind": "계열" if r.get("is_class") == "True" else "직접", "claude": "", "claude_reason": "", "review": ""})
    return out


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (c - m) / d, (c + m) / d


def decision(r: dict) -> str:
    return ((r.get("review") or "").strip() or (r.get("claude") or "").strip()).upper()


def score(rows: list[dict]) -> list[dict]:
    by: dict[str, list] = defaultdict(list)
    for r in rows:
        if decision(r) in ("O", "X"):
            by[r["bin"]].append(r)
    out = []
    for name, _, _ in DIRECT_BINS + CLASS_BINS:
        rs = by.get(name, [])
        k = sum(decision(r) == "O" for r in rs)
        lo, hi = wilson(k, len(rs))
        out.append({"bin": name, "n": len(rs), "ok": k, "precision": k / len(rs) if rs else 0.0, "lo": lo, "hi": hi,
                    "human": sum(bool((r.get("review") or "").strip()) for r in rs),
                    "changed": sum(bool((r.get("review") or "").strip()) and decision(r) != (r.get("claude") or "").strip().upper()
                                   for r in rs)})
    return out


def write_md(stats: list[dict], rows: list[dict], path: Path) -> None:
    lines = ["# 병용 관계 구간별 정밀도 (#144)", "",
             f"`de/scripts/checks/label_precision.py` 출력. 표본: 검수 안 된 candidate를 지지 수 구간별 무작위 {PER_BIN}개 (시드 {SEED}), "
             "같은 성분 쌍은 한 번. 판정: Claude 1차 + 사용자 확인(바꾼 것만 review 열). 신뢰구간은 Wilson 95%.", "",
             "| 구간 | 표본 | 정밀도 | 95% 신뢰구간 | 사용자 확인 | 1차 판정에서 바뀜 |", "|---|---:|---:|---|---:|---:|"]
    for s in stats:
        lines.append(f"| {s['bin']} | {s['n']} | {s['precision']:.0%} ({s['ok']}/{s['n']}) | {s['lo']:.0%}–{s['hi']:.0%} "
                     f"| {s['human']} | {s['changed']} |")
    lines += ["", "## 기존 검수와 적재 신뢰도", "",
              "- 기존 검수 317쌍(`review_top.csv`, 대부분 지지 20 이상): Claude 1차 판정 O 295/317 (93%). 사람 확인은 없음",
              "- 적재 신뢰도(`INTERACTS_CAUTION.confidence`, `INTERACTS_CAUTION_CLASS.confidence`, `load_graph.confidence`): "
              "검수 O → reviewed, 직접 관계 지지 10 이상 → high, 3–9 → medium, 0–2 → low, 계열 간선 → medium. "
              "판정은 신뢰도와 무관하게 그대로 (사용자 결정, 화면 표시는 5단계)",
              "- 표본은 검수 파일로 함께 반영 (`--review review_top.csv,review_sample.csv`): X → candidate 해제, O → reviewed"]
    lines += ["", "## X 판정", "", "| 구간 | 주어 → 상대 | 관계 | 지지 | 사유 | 근거 |", "|---|---|---|---:|---|---|"]
    for r in rows:
        if decision(r) == "X":
            lines.append(f"| {r['bin']} | {r['subject']} → {r['partner']} | {r['relation']} | {r['support']} "
                         f"| {(r.get('claude_reason') or '').replace('|', '／')} | {(r['evidence'] or '').replace('|', '／')[:140]} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("sample")
    a.add_argument("--csv", default=str(HERE.parent / "etl" / "label_interactions_review.csv"))
    a.add_argument("--out", default=str(HERE.parent / "etl" / "review_sample.csv"))
    b = sub.add_parser("score")
    b.add_argument("--sample", default=str(HERE.parent / "etl" / "review_sample.csv"))
    b.add_argument("--out", default=str(ROOT / "docs" / "label_precision.md"))
    args = ap.parse_args()
    if args.cmd == "sample":
        with open(args.csv, encoding="utf-8-sig") as f:
            rows = sample(list(csv.DictReader(f)), judged_classes())
        with open(args.out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(rows)
        print(f"표본 {len(rows)}행 → {args.out}")
    else:
        with open(args.sample, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        stats = score(rows)
        write_md(stats, rows, Path(args.out))
        for s in stats:
            print(f"{s['bin']:14} {s['ok']}/{s['n']} {s['precision']:.0%} ({s['lo']:.0%}–{s['hi']:.0%})")


if __name__ == "__main__":
    main()
