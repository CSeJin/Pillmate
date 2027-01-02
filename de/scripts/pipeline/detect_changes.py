"""
[PIPELINE] 변경 감지: 이번 silver가 직전 수집본과 같은지 (#192)
=====
check_silver와 같은 원천(CHECKS)마다 RUN_DATE 폴더와 직전 날짜 폴더의 건수·내용 해시를 비교한다.
모두 같으면 그래프 적재·파생물·임베딩을 건너뛴다 (DAG의 detect_changes가 ShortCircuit).

  해시: 파일마다 items(없으면 문서 전체)의 각 항목을 정렬 JSON으로 sha256 → 항목 해시를 정렬해 다시 sha256
        (파일 나눔·항목 순서와 무관). 실행 시각 필드(etl_at·crawled_at 등)는 빼고 계산
  상태: changed(건수나 해시 다름) / same / stale(이번에 수집 생략, 직전 폴더를 씀 → same 취급) / new(직전 없음)
  캐시: gold/reports/<날짜>/silver_fingerprint.json (직전 날짜 것은 다시 내려받지 않음)

결과: gold/reports/<RUN_DATE>/changes.json
종료 코드: 0 = 바뀜(뒤 단계 실행), 99 = 바뀐 원천 없음(뒤 단계 건너뜀), 그 밖 = 오류

사용:
  RUN_DATE=2027-01-09 python pipeline/detect_changes.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

UNCHANGED_EXIT = 99
# 실행할 때마다 바뀌는 필드 (내용이 같아도 해시가 달라지지 않게 뺌)
VOLATILE = {"etl_at", "crawled_at", "created_at", "generated_at", "generated", "collected_at", "checked_at"}


def strip_volatile(x):
    if isinstance(x, dict):
        return {k: strip_volatile(v) for k, v in x.items() if k not in VOLATILE}
    if isinstance(x, list):
        return [strip_volatile(v) for v in x]
    return x


def items_of(doc) -> list:
    if isinstance(doc, dict) and isinstance(doc.get("items"), list):
        return doc["items"]
    if isinstance(doc, list):
        return doc
    return [] if doc is None else [doc]


def item_digest(item) -> str:
    s = json.dumps(strip_volatile(item), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def fingerprint(docs) -> dict:
    """docs: JSON 문서들 → {count, sha256}"""
    digests = sorted(item_digest(it) for d in docs for it in items_of(d))
    return {"count": len(digests), "sha256": hashlib.sha256("\n".join(digests).encode()).hexdigest()}


def compare(name: str, prefix: str, cur: dict | None, prev: dict | None, prev_date: str | None) -> dict:
    row = {"name": name, "prefix": prefix, "previous_date": prev_date,
           "count": (cur or {}).get("count"), "previous_count": (prev or {}).get("count")}
    if cur is None:
        row["status"] = "stale" if prev_date else "missing"
    elif prev is None:
        row["status"] = "new"
    elif cur["count"] != prev["count"] or cur["sha256"] != prev["sha256"]:
        row["status"] = "changed"
    else:
        row["status"] = "same"
    return row


def decide(rows: list[dict]) -> bool:
    """바뀐 원천이 하나라도 있으면 True"""
    return any(r["status"] in ("changed", "new") for r in rows)


def fingerprint_key(date: str) -> str:
    return f"gold/reports/{date}/silver_fingerprint.json"


def main() -> int:
    from loguru import logger
    from check_silver import CHECKS, list_by_date
    from utils_s3 import download_json, key_exists, run_date, upload_json

    rd = run_date()
    cache: dict[str, dict] = {}

    def load_cache(date: str) -> dict:
        if date not in cache:
            k = fingerprint_key(date)
            cache[date] = (download_json(k) or {}) if key_exists(k) else {}
        return cache[date]

    def fp(prefix: str, date: str, files: list) -> dict:
        c = load_cache(date)
        if prefix not in c:
            c[prefix] = fingerprint(download_json(k) for k, _ in sorted(files))
            c["_dirty"] = True
        return c[prefix]

    logger.info(f"변경 감지 | RUN_DATE={rd}")
    rows = []
    for name, prefix, _kind in CHECKS:
        by_date = list_by_date(prefix)
        prev_dates = sorted(d for d in by_date if d < rd)
        prev_date = prev_dates[-1] if prev_dates else None
        cur = fp(prefix, rd, by_date[rd]) if rd in by_date else None
        prev = fp(prefix, prev_date, by_date[prev_date]) if prev_date else None
        row = compare(name, prefix, cur, prev, prev_date)
        rows.append(row)
        icon = {"changed": "🔄", "same": "＝", "stale": "⏭️", "new": "🆕", "missing": "❓"}[row["status"]]
        logger.info(f"  {icon} {name:24} {row['status']:8} {row['previous_count']} → {row['count']} (직전 {prev_date})")

    for date, c in cache.items():
        if c.pop("_dirty", False):
            upload_json(c, fingerprint_key(date))
    changed = decide(rows)
    report = {"run_date": rd, "checked_at": datetime.now().isoformat(timespec="seconds"), "changed": changed,
              "changed_sources": [r["name"] for r in rows if r["status"] in ("changed", "new")], "sources": rows}
    upload_json(report, f"gold/reports/{rd}/changes.json")
    if changed:
        logger.info(f"🔄 바뀐 원천 {len(report['changed_sources'])}개 → 그래프·파생물 단계 진행")
        return 0
    logger.info("＝ 바뀐 원천 없음 → 그래프·파생물·임베딩 단계 건너뜀")
    return UNCHANGED_EXIT


if __name__ == "__main__":
    sys.exit(main())
