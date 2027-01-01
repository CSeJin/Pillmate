"""그래프 적재 통계 리포트와 직전 실행 대비 경고 (#191)

load_graph.py가 전체 적재(--only-* 아님)를 마치면 호출한다.
  gold/reports/<RUN_DATE>/graph_load_<target>.json
    stats               : GraphData.stats (CONTAINS_D코드연결·CONTAINS_염이름매칭연결 등)
    code_map_materials  : code_map으로 DUR 성분에 연결된 원료코드 목록
    compare             : 직전 날짜 리포트 대비 바뀐 통계·사라진 원료
    warnings            : 크게 바뀐 항목 (#189 DUR 염 이름 통합처럼 데이터 원천이 바뀐 것을 알아채기 위함)
경고는 DAG를 실패시키지 않는다 (판정이 맞는지는 check_graph가 본다). 로그와 리포트로 남긴다.
"""
from __future__ import annotations

import re

# 직전 대비 비율로 보는 통계 (키, 최소 차이)
WATCHED = {
    "CONTAINS_D코드연결": 500,
    "CONTAINS_이름매칭연결": 200,
    "CONTAINS_염이름매칭연결": 100,
    "CONTAINS_DUR외성분": 500,
    "병용금기_코드없음_스킵": 50,
}
MAX_RATIO = 0.3              # 30% 넘게 바뀌면 경고
MAX_REMOVED_MATERIALS = 20   # code_map 원료가 이만큼 넘게 사라지면 경고
_KEY_RE = re.compile(r"^gold/reports/(\d{4}-\d{2}-\d{2})/graph_load_(\w+)\.json$")


def build_report(stats: dict, m2d: dict, run_date: str, target: str) -> dict:
    return {"run_date": run_date, "target": target,
            "stats": {k: int(v) for k, v in sorted(stats.items())},
            "code_map_materials": sorted(m2d)}


def previous_key(keys: list[str], run_date: str, target: str) -> str | None:
    """run_date보다 앞선 날짜 중 가장 최근의 같은 target 리포트"""
    dated = [(m.group(1), k) for k in keys if (m := _KEY_RE.match(k)) and m.group(2) == target and m.group(1) < run_date]
    return max(dated)[1] if dated else None


def compare(prev: dict | None, cur: dict) -> tuple[dict, list[str]]:
    """(비교표, 경고 문장들). prev가 없으면 비교 없음"""
    if not prev:
        return {"base": None}, []
    out = {"base": prev.get("run_date"), "stats": {}, "removed_materials": [], "added_materials": 0}
    warns = []
    for k, min_diff in WATCHED.items():
        a, b = int(prev.get("stats", {}).get(k, 0)), int(cur["stats"].get(k, 0))
        out["stats"][k] = {"prev": a, "cur": b, "diff": b - a}
        if abs(b - a) >= min_diff and (a == 0 or abs(b - a) / a > MAX_RATIO):
            warns.append(f"{k}: {a:,} → {b:,} ({b - a:+,}" + (f", {(b - a) / a:+.0%})" if a else ")"))
    before, after = set(prev.get("code_map_materials", [])), set(cur["code_map_materials"])
    removed = sorted(before - after)
    out["removed_materials"] = removed
    out["added_materials"] = len(after - before)
    if len(removed) > MAX_REMOVED_MATERIALS:
        warns.append(f"code_map 원료 {len(removed):,}개 사라짐 (예: {', '.join(removed[:8])})")
    return out, warns


def write(g, target: str) -> dict:
    """리포트 만들기 → 직전과 비교 → S3 업로드. 반환: 리포트"""
    from loguru import logger
    from utils_s3 import list_keys, download_json, upload_json, run_date

    rd = run_date()
    rep = build_report(g.stats, g.m2d, rd, target)
    prev_key = previous_key(list_keys("gold/reports/"), rd, target)
    rep["compare"], rep["warnings"] = compare(download_json(prev_key) if prev_key else None, rep)
    key = f"gold/reports/{rd}/graph_load_{target}.json"
    if not upload_json(rep, key):
        raise RuntimeError(f"적재 리포트 업로드 실패: {key}")
    logger.info(f"  적재 리포트: {key} (직전 {rep['compare']['base'] or '없음'})")
    for w in rep["warnings"]:
        logger.warning(f"  ⚠️ 직전 대비 크게 바뀜: {w}")
    return rep
