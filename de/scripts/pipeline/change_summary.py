"""
[PIPELINE] 변경 요약 리포트 (#192)
=====
이번 RUN_DATE와 직전 수집본을 비교해 한 장으로 정리하고, --notify면 알림으로 보낸다.

  1. 원천 변경 (detect_changes의 changes.json): 바뀐 원천, 건수
  2. 제품 (silver/drugs/drug_permit): 신규·삭제 품목, 유효 일반의약품 신규·빠짐, 허가 취소로 바뀐 품목
  3. 그래프 (gold/reports/<날짜>/graph_check_local.json의 관계 수): 병용금기(CONTRAINDICATED_WITH)·
     병용 주의(INTERACTS_CAUTION·INTERACTS_CAUTION_CLASS)·CONTAINS 증감, 적재 경고(graph_load_local.json)
  4. 파생물 (silver/drug_classes, silver/derived/*): 항목 수 변화
변경이 없어 그래프 단계를 건너뛴 회차는 1·2만 채운다.

결과: gold/reports/<RUN_DATE>/change_summary.{md,json}
사용:
  RUN_DATE=2027-01-09 python pipeline/change_summary.py [--notify]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

GRAPH_KEYS = [("CONTRAINDICATED_WITH", "병용금기 간선"), ("INTERACTS_CAUTION", "병용 주의 간선"),
              ("INTERACTS_CAUTION_CLASS", "병용 주의 계열 간선"), ("CONTAINS", "성분 연결"),
              ("Drug", "제품 노드"), ("Ingredient", "성분 노드")]
DERIVED = [("drug_classes", "silver/drug_classes"), ("drug_lexicon", "silver/derived/drug_lexicon"),
           ("atc_inferred", "silver/derived/atc_inferred"), ("herbal_ingredients", "silver/derived/herbal_ingredients")]
_DATE_RE = re.compile(r"/(\d{4}-\d{2}-\d{2})/")
EXAMPLES = 5


# ── 순수 함수 (테스트) ───────────────────────────────────
def product_index(items) -> dict[str, dict]:
    """허가정보 항목들 → item_seq: {name, otc_active, active}"""
    out = {}
    for x in items:
        m = x.get("metadata", x)
        seq = str(m.get("item_seq") or "")
        if seq:
            active = bool(m.get("is_active", True))
            out[seq] = {"name": m.get("name", ""), "active": active, "otc_active": active and bool(m.get("is_otc"))}
    return out


def product_diff(prev: dict[str, dict], cur: dict[str, dict]) -> dict:
    def names(seqs, src):
        return [src[s]["name"] for s in sorted(seqs)[:EXAMPLES]]
    added, removed = set(cur) - set(prev), set(prev) - set(cur)
    otc_prev = {s for s, v in prev.items() if v["otc_active"]}
    otc_cur = {s for s, v in cur.items() if v["otc_active"]}
    cancelled = {s for s in set(prev) & set(cur) if prev[s]["active"] and not cur[s]["active"]}
    return {"total": [len(prev), len(cur)], "added": len(added), "removed": len(removed),
            "otc_added": len(otc_cur - otc_prev), "otc_removed": len(otc_prev - otc_cur),
            "cancelled": len(cancelled),
            "examples": {"otc_added": names(otc_cur - otc_prev, cur), "otc_removed": names(otc_prev - otc_cur, prev),
                         "cancelled": names(cancelled, cur)}}


def count_fields(doc) -> dict[str, int]:
    """파생물 문서의 목록·사전 필드 길이 (classes·ingredients·products·items …)"""
    if not isinstance(doc, dict):
        return {"items": len(doc)} if isinstance(doc, list) else {}
    return {k: len(v) for k, v in doc.items() if isinstance(v, (list, dict)) and not k.startswith("_")}


def diff_counts(prev: dict | None, cur: dict | None, keys) -> list[tuple[str, int | None, int | None]]:
    prev, cur = prev or {}, cur or {}
    return [(label, prev.get(k), cur.get(k)) for k, label in keys]


def fmt_diff(a, b) -> str:
    if a is None and b is None:
        return "— | — | —"
    if a is None or b is None:
        return f"{'—' if a is None else f'{a:,}'} | {'—' if b is None else f'{b:,}'} | —"
    return f"{a:,} | {b:,} | {b - a:+,}"


def previous_date(dates, run_date: str) -> str | None:
    older = sorted(d for d in dates if d < run_date)
    return older[-1] if older else None


def render(s: dict) -> str:
    rd, L = s["run_date"], []
    ch = s.get("changes") or {}
    L.append(f"# 변경 요약 ({rd})\n")
    if ch:
        srcs = ch.get("changed_sources") or []
        L.append(f"- 원천 변경: {', '.join(srcs) if srcs else '없음'}"
                 + ("" if ch.get("changed") else " → 그래프·파생물·임베딩 건너뜀"))
    p = s.get("products")
    if p:
        L.append(f"- 허가 품목 ({s['product_base']} → {rd}): {p['total'][0]:,} → {p['total'][1]:,}, "
                 f"신규 {p['added']:,}·삭제 {p['removed']:,}·허가 취소 전환 {p['cancelled']:,}")
        L.append(f"- 유효 일반의약품: 신규 {p['otc_added']:,}·빠짐 {p['otc_removed']:,}")
        for k, label in (("otc_added", "신규 예"), ("otc_removed", "빠짐 예"), ("cancelled", "취소 예")):
            if p["examples"][k]:
                L.append(f"  - {label}: {', '.join(p['examples'][k])}")
    if s.get("graph"):
        L.append(f"\n## 그래프 (직전 {s.get('graph_base') or '없음'})\n\n| 항목 | 직전 | 이번 | 차이 |\n|---|---:|---:|---:|")
        L += [f"| {label} | {fmt_diff(a, b)} |" for label, a, b in s["graph"]]
    for w in s.get("load_warnings") or []:
        L.append(f"- ⚠️ 적재 경고: {w}")
    if s.get("derived"):
        L.append("\n## 파생물\n\n| 파생물 | 항목 | 직전 | 이번 | 차이 |\n|---|---|---:|---:|---:|")
        for name, rows in s["derived"].items():
            L += [f"| {name} | {k} | {fmt_diff(a, b)} |" for k, a, b in rows]
    return "\n".join(L) + "\n"


def headline(s: dict) -> str:
    """알림 첫 줄"""
    ch, p = s.get("changes") or {}, s.get("products") or {}
    parts = ["변경 있음" if ch.get("changed") else "변경 없음(그래프 단계 건너뜀)"]
    if p:
        parts.append(f"일반약 +{p['otc_added']}/-{p['otc_removed']}")
    g = {label: (a, b) for label, a, b in s.get("graph") or []}
    for label in ("병용금기 간선", "병용 주의 간선"):
        a, b = g.get(label, (None, None))
        if a is not None and b is not None:
            parts.append(f"{label.replace(' 간선', '')} {b - a:+,}")
    return " · ".join(parts)


# ── S3 ────────────────────────────────────────────────
def dated(prefix: str) -> dict[str, list[str]]:
    from utils_s3 import list_keys
    out: dict[str, list[str]] = {}
    for k in list_keys(prefix.rstrip("/") + "/"):
        if (m := _DATE_RE.search(k[len(prefix):] if k.startswith(prefix) else k)) and k.endswith(".json") \
                and not k.endswith("_manifest.json"):
            out.setdefault(m.group(1), []).append(k)
    return out


def build(rd: str) -> dict:
    from utils_s3 import download_json, key_exists

    def get(key):
        return download_json(key) if key_exists(key) else None

    s = {"run_date": rd, "changes": get(f"gold/reports/{rd}/changes.json")}
    permits = dated("silver/drugs/drug_permit")
    base = previous_date(permits, rd)
    if rd in permits and base:
        def idx(d):
            return product_index(it for k in permits[d] for it in (download_json(k) or {}).get("items", []))
        s["product_base"], s["products"] = base, product_diff(idx(base), idx(rd))

    cur = get(f"gold/reports/{rd}/graph_check_local.json")
    if cur:
        from utils_s3 import list_keys
        dates = [m.group(1) for k in list_keys("gold/reports/")
                 if (m := re.match(r"gold/reports/(\d{4}-\d{2}-\d{2})/graph_check_local\.json$", k))]
        gb = previous_date(dates, rd)
        prev = get(f"gold/reports/{gb}/graph_check_local.json") if gb else None
        s["graph_base"], s["graph"] = gb, diff_counts((prev or {}).get("counts"), cur.get("counts"), GRAPH_KEYS)
        s["load_warnings"] = (get(f"gold/reports/{rd}/graph_load_local.json") or {}).get("warnings", [])

        derived = {}
        for name, prefix in DERIVED:
            by = dated(prefix)
            if rd not in by:
                continue
            db = previous_date(by, rd)
            c = count_fields(download_json(sorted(by[rd])[0]))
            p = count_fields(download_json(sorted(by[db])[0])) if db else {}
            derived[name] = [(k, p.get(k), c.get(k)) for k in sorted(set(c) | set(p))]
        s["derived"] = derived
    return s


def main() -> int:
    from notify import report_links, send
    from utils_s3 import BUCKET, get_s3_client, run_date, upload_json

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--notify", action="store_true", help="요약을 PILLMATE_ALERT_WEBHOOK으로 보냄")
    args = ap.parse_args()
    rd = run_date()
    s = build(rd)
    md = render(s)
    print(md)
    upload_json(s, f"gold/reports/{rd}/change_summary.json")
    get_s3_client().put_object(Bucket=BUCKET, Key=f"gold/reports/{rd}/change_summary.md",
                               Body=md.encode("utf-8"), ContentType="text/markdown; charset=utf-8")
    if args.notify:
        send(f"✅ drug_rag_pipeline {rd} 완료: {headline(s)}\n\n{md}\n리포트: {report_links(rd)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
