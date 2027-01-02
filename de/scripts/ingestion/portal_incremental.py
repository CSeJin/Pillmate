"""
[수집 3 보조] 국가건강정보포털 증분 수집 계획 (#192)
=====
갱신 전략 (docs/DATA.md 11-5)
  - DUR·허가정보·e약은요: 주마다 새 RUN_DATE 폴더에 전체 수집 (Full Refresh)
  - 국가건강정보포털: 목록은 매번 새로 받고, 직전 수집본에 있는 질환 페이지는 S3 복사, 새 질환만 크롤링 (증분)
    질환 설명은 자주 바뀌지 않지만 본문 수정도 따라가도록, 마지막 전체 크롤링이 full_every_days(기본 28일)보다
    오래되면 전체 크롤링

결과: gold/reports/<RUN_DATE>/portal_crawl.json
  mode      : full | incremental
  base      : 복사해 온 직전 수집 날짜 (full이면 없음)
  full_date : 본문을 마지막으로 전체 크롤링한 날짜 (다음 회차가 전체 크롤링 여부를 정할 때 씀)
  stats     : 신체계통별 listed·ok(크롤링)·copied(복사)·skip(이미 있음)·fail
"""
from __future__ import annotations

import re
from datetime import date

PREFIX = "bronze/crawl/health_portal/"
SILVER_PREFIX = "silver/symptoms/health_portal/"
_DATE_RE = re.compile(r"^bronze/crawl/health_portal/(\d{4}-\d{2}-\d{2})/")
_SILVER_RE = re.compile(r"^silver/symptoms/health_portal/(\d{4}-\d{2}-\d{2})/")


def report_key(run_date: str) -> str:
    return f"gold/reports/{run_date}/portal_crawl.json"


def bronze_dates(keys: list[str]) -> list[str]:
    return sorted({m.group(1) for k in keys if (m := _DATE_RE.match(k))})


def silver_dates(keys: list[str]) -> list[str]:
    return sorted({m.group(1) for k in keys if (m := _SILVER_RE.match(k))})


def plan(run_date: str, dates: list[str], reports: dict[str, dict], full_every_days: int = 28,
         force_full: bool = False, completed: set[str] | frozenset = frozenset()) -> dict:
    """증분/전체 결정.
    dates   : bronze에 있는 수집 날짜들
    reports : 날짜 → 그 날짜 portal_crawl.json (없으면 빠짐. #192 이전 수집본은 리포트가 없어 그 날짜가 전체 크롤링 날짜)
    completed: ETL까지 끝난 날짜 (silver/symptoms/health_portal에 폴더가 있음)
    직전 수집본은 run_date보다 앞선 날짜 중 끝까지 돈 회차(리포트나 silver가 있음)의 가장 최근 날짜.
    중간에 멈춘 회차(bronze 일부만 있음)는 쓰지 않는다. 둘 다 없으면 전체 크롤링"""
    older = [d for d in dates if d < run_date]
    done = [d for d in older if d in reports or d in completed]
    base = (done or [None])[-1]
    if force_full or not base:
        return {"mode": "full", "base": None, "full_date": run_date,
                "reason": "전체 크롤링 지정" if force_full else "직전 수집본 없음"}
    full_date = (reports.get(base) or {}).get("full_date") or base
    age = (date.fromisoformat(run_date) - date.fromisoformat(full_date)).days
    if age >= full_every_days:
        return {"mode": "full", "base": None, "full_date": run_date,
                "reason": f"마지막 전체 크롤링 {full_date} ({age}일 전) ≥ {full_every_days}일"}
    return {"mode": "incremental", "base": base, "full_date": full_date,
            "reason": f"직전 {base}에서 복사, 마지막 전체 크롤링 {full_date} ({age}일 전)"}


def base_key(new_key: str, run_date: str, base: str) -> str:
    """bronze/crawl/health_portal/<run_date>/X.json → <base>/X.json"""
    return new_key.replace(f"{PREFIX}{run_date}/", f"{PREFIX}{base}/", 1)


def load_plan(run_date: str, full_every_days: int, force_full: bool) -> tuple[dict, set[str]]:
    """S3를 읽어 plan() 결정 + 직전 수집본 키 집합 (복사할 때 있는지 확인용)"""
    from utils_s3 import download_json, key_exists, list_keys

    keys = list_keys(PREFIX)
    dates = bronze_dates(keys)
    reports = {d: download_json(report_key(d)) for d in dates if d < run_date and key_exists(report_key(d))}
    completed = set(silver_dates(list_keys(SILVER_PREFIX)))
    p = plan(run_date, dates, reports, full_every_days, force_full, completed)
    base_keys = {k for k in keys if p["base"] and k.startswith(f"{PREFIX}{p['base']}/")}
    return p, base_keys
