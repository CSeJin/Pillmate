"""병용 관계 검수 기록 (#145): de/scripts/etl/reviews.csv 하나로 관리.

열은 etl_label_interaction.apply_review가 읽는 형식과 같다 (subject_code·partner_code·claude·review).
  claude  1차 판정 (O/X, 기존 review_top.csv·review_sample.csv에서 옴)
  review  사람 판정 (비우면 claude를 따름)
같은 성분 쌍(방향 무관, 계열은 성분 → C:계열)은 한 행.

  python reviews.py migrate      # review_top.csv + review_sample.csv → reviews.csv (뒤 파일 우선)
"""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ETL = HERE.parent / "etl"
REVIEWS = ETL / "reviews.csv"
FIELDS = ["subject_code", "partner_code", "subject", "partner", "kind", "relation", "severity", "support",
          "claude", "claude_reason", "review", "note", "updated_at", "source", "evidence", "evidence_seq"]


def pair_key(subject_code: str, partner_code: str) -> tuple:
    """계열(C:…)은 방향이 있음(성분 → 계열), 성분 쌍은 방향 무관 (apply_review와 같은 키)"""
    return tuple(sorted((subject_code, partner_code)))


def decision(r: dict) -> str:
    return ((r.get("review") or "").strip() or (r.get("claude") or "").strip()).upper()


def read_csv(path: Path) -> list[dict]:
    if not Path(path).is_file():
        return []
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def load(path: Path = REVIEWS) -> dict[tuple, dict]:
    return {pair_key(r["subject_code"], r["partner_code"]): r for r in read_csv(path)}


def save(reviews: dict[tuple, dict], path: Path = REVIEWS) -> None:
    rows = sorted(reviews.values(), key=lambda r: (r.get("source", ""), r["subject"], r["partner"]))
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def upsert(reviews: dict[tuple, dict], row: dict, verdict: str, note: str = "", now: str | None = None) -> dict:
    """사람 판정 입력. 1차 판정(claude)은 남기고 review·note·updated_at만 바꿈. verdict ''이면 사람 판정 지움"""
    k = pair_key(row["subject_code"], row["partner_code"])
    cur = dict(reviews.get(k) or {f: row.get(f, "") for f in FIELDS})
    for f in ("subject", "partner", "kind", "relation", "severity", "support", "evidence", "evidence_seq"):
        cur[f] = cur.get(f) or row.get(f, "")
    cur["review"] = verdict.upper()
    cur["note"] = note
    cur["updated_at"] = now or datetime.now().isoformat(timespec="seconds")
    cur["source"] = cur.get("source") or "tool"
    reviews[k] = cur
    return cur


def migrate(files: list[tuple[Path, str]]) -> dict[tuple, dict]:
    """[(파일, 출처 이름)] → 검수 기록. 뒤 파일이 같은 쌍을 덮음"""
    out: dict[tuple, dict] = {}
    for path, source in files:
        for r in read_csv(path):
            if decision(r) not in ("O", "X"):
                continue
            kind = r.get("kind") or ("계열" if r["partner_code"].startswith("C:") else "직접")
            out[pair_key(r["subject_code"], r["partner_code"])] = {
                **{f: r.get(f, "") for f in FIELDS}, "kind": kind, "source": source,
                "claude": (r.get("claude") or "").strip().upper(), "review": (r.get("review") or "").strip().upper()}
    return out


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["migrate"])
    ap.add_argument("--out", default=str(REVIEWS))
    args = ap.parse_args()
    reviews = migrate([(ETL / "review_top.csv", "review_top (#72·3단계)"), (ETL / "review_sample.csv", "review_sample (#144)")])
    save(reviews, Path(args.out))
    o = sum(decision(r) == "O" for r in reviews.values())
    print(f"검수 기록 {len(reviews)}쌍 (O {o} / X {len(reviews) - o}) → {args.out}")


if __name__ == "__main__":
    main()
