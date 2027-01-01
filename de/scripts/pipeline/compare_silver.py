"""
[PIPELINE] 두 수집본(silver 날짜 폴더) 건수 비교표 (#189)
=====
check_silver는 큰 원천을 파일 크기로만 비교하므로, 데이터 기준일을 바꿀 때 실제 건수를 나란히 본다.

  - 허가정보 제품: 전체 / 일반·전문(허가 유효) / 취소(취하 포함)
  - DUR 성분: 병용금기 성분 쌍, 환자군(임부·연령·노인) 등 유형별 건수
  - DUR 품목: 병용금기 품목 쌍 등 유형별 건수
  - e약은요 문서 수, 허가 주성분 행, 원료코드 매핑

사용 (S3 접속 필요):
  PILLMATE_ENV=local python de/scripts/pipeline/compare_silver.py --base 2026-10-22 --new 2027-01-02
  결과: 표준출력 마크다운 표 (--out 파일 경로를 주면 파일에도 씀)
  DAG(#191): --base 없이 --upload → 허가정보 바로 앞 날짜와 비교해 gold/reports/<RUN_DATE>/silver_compare.md
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE.parent))
from agents.core.config import load_project_env  # noqa: E402

load_project_env()   # PILLMATE_ENV=local이면 config/.env.local → config/.env (utils_s3가 import 때 버킷을 읽으므로 먼저)

import re  # noqa: E402

from utils_s3 import download_json, list_keys  # noqa: E402

_DATE_RE = re.compile(r"/(\d{4}-\d{2}-\d{2})/")
BASE_PREFIX = "silver/drugs/drug_permit"   # 이전 기준일은 허가정보 날짜 폴더로 찾음

DUR_TYPES = ["combination_ban", "pregnancy_ban", "age_specific_ban", "elderly_caution",
             "dose_caution", "dosing_period_caution", "effect_duplicate"]
DUR_LABEL = {"combination_ban": "병용금기", "pregnancy_ban": "임부금기", "age_specific_ban": "연령금기",
             "elderly_caution": "노인주의", "dose_caution": "용량주의",
             "dosing_period_caution": "투여기간주의", "effect_duplicate": "효능군중복"}


def keys_at(prefix: str, date: str) -> list[str]:
    return [k for k in list_keys(prefix.rstrip("/") + "/") if f"/{date}/" in k and k.endswith(".json")
            and not k.endswith("_manifest.json")]


def count_at(prefix: str, date: str) -> int:
    """batch JSON의 count 합 (없으면 items 길이)"""
    n = 0
    for k in keys_at(prefix, date):
        d = download_json(k) or {}
        n += d.get("count", len(d.get("items", [])))
    return n


def permit_counts(date: str) -> dict[str, int]:
    c = {"전체": 0, "일반(유효)": 0, "전문(유효)": 0, "취소": 0}
    for k in keys_at("silver/drugs/drug_permit", date):
        for x in (download_json(k) or {}).get("items", []):
            m = x.get("metadata", x)
            c["전체"] += 1
            if not m.get("is_active", True):
                c["취소"] += 1
            elif m.get("is_otc"):
                c["일반(유효)"] += 1
            elif m.get("etc_otc") == "전문의약품":
                c["전문(유효)"] += 1
    return c


def collect(date: str) -> list[tuple[str, int]]:
    rows = [(f"허가 제품 {k}", v) for k, v in permit_counts(date).items()]
    rows.append(("허가 주성분 행", count_at("silver/drug_ingredients", date)))
    rows += [(f"DUR 성분 {DUR_LABEL[t]}", count_at(f"silver/dur_ingredient/{t}", date)) for t in DUR_TYPES]
    rows.append(("DUR 원료코드 매핑", count_at("silver/dur_ingredient/code_map", date)))
    rows += [(f"DUR 품목 {DUR_LABEL[t]}", count_at(f"silver/dur_interactions/{t}", date)) for t in DUR_TYPES]
    rows.append(("e약은요 문서", count_at("silver/drugs/public_drug", date)))
    return rows


def table(base: str, new: str) -> str:
    a, b = collect(base), dict(collect(new))
    lines = [f"| 항목 | {base} | {new} | 차이 | 비율 |", "|---|---:|---:|---:|---:|"]
    for name, x in a:
        y = b.get(name, 0)
        ratio = f"{(y - x) / x:+.1%}" if x else ("—" if not y else "신규")
        lines.append(f"| {name} | {x:,} | {y:,} | {y - x:+,} | {ratio} |")
    return "\n".join(lines)


def previous_date(keys: list[str], new: str) -> str | None:
    """키 목록의 날짜 폴더 중 new보다 앞선 가장 최근 날짜"""
    dates = {m.group(1) for k in keys if (m := _DATE_RE.search(k))}
    older = sorted(d for d in dates if d < new)
    return older[-1] if older else None


def report_key(new: str) -> str:
    return f"gold/reports/{new}/silver_compare.md"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", help="이전 기준일 (예: 2026-10-22). 비우면 허가정보 silver에서 --new 바로 앞 날짜")
    ap.add_argument("--new", default=os.getenv("RUN_DATE"), help="새 RUN_DATE (기본: 환경변수 RUN_DATE)")
    ap.add_argument("--out", help="마크다운 표를 쓸 파일")
    ap.add_argument("--upload", action="store_true", help="gold/reports/<new>/silver_compare.md 로 올림 (#191, #192 변경 요약 입력)")
    args = ap.parse_args()
    if not args.new:
        ap.error("--new 또는 RUN_DATE가 필요")
    base = args.base or previous_date(list_keys(BASE_PREFIX + "/"), args.new)
    if not base:
        md = f"# silver 비교 ({args.new})\n\n이전 수집본이 없어 비교하지 않음\n"
    else:
        md = f"# silver 비교 ({base} → {args.new})\n\n`de/scripts/pipeline/compare_silver.py`\n\n" + table(base, args.new) + "\n"
    print(md)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
    if args.upload:
        key = report_key(args.new)
        data = md.encode("utf-8")
        from utils_s3 import BUCKET, get_s3_client
        get_s3_client().put_object(Bucket=BUCKET, Key=key, Body=data, ContentType="text/markdown; charset=utf-8")
        print(f"업로드: s3://{BUCKET}/{key}")


if __name__ == "__main__":
    main()
