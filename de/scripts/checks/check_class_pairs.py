"""
[확인] 계열 표현 인식(label-rules-v9, #142) 전후 비교와 계열 경유로 새로 판단 가능해진 성분 쌍

목적
  v9는 라벨의 계열 표현('항응고제(와파린 등)', '비스테로이드소염제(아세틸살리실산 제외)')을
  계열 코드(C:항응고제)로 연결해 (성분)-[:INTERACTS_CAUTION_CLASS]->(계열)로 적재한다.
  같은 silver 입력으로 계열 인식을 끄고/켜서
    ① 직접 성분 관계(성분 쌍 행)의 판정·근거가 모두 같은지 (변화 0이어야 함)
    ② 계열 candidate 행·간선 수 (관계별: caution·contra / consult = 상호작용 표현 없는 상담 권고 목록)
    ③ 계열 경유로 새로 판단 가능해진 성분 쌍 수: 계열 간선의 성분 × 그 계열 소속 성분(제외 성분·자기 자신 뺌) 중
       직접 관계(허가정보 candidate·DUR 병용금기)가 없는 쌍
  을 docs/label_class.md에 기록한다.

사용법 (de/scripts/checks 에서, etl 업로드와 같은 옵션으로)
  python check_class_pairs.py --review ../etl/review_top.csv
"""
import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

from loguru import logger

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "etl"))
import etl_label_interaction as E  # noqa: E402

JUDGMENT = ["relation", "severity", "effects", "support", "total", "combo_named", "candidate", "reviewed",
            "in_dur_contra", "evidence", "evidence_seq"]
SAMPLE_CLASSES = ["항응고제", "항혈소판제", "NSAIDs", "SSRI", "MAO 억제제", "이뇨제", "부신피질호르몬제", "중추신경억제제"]


def run_rules(products, g, index, linking: bool, args) -> list[dict]:
    saved = E.CLASS_LINKING
    E.CLASS_LINKING = linking
    try:
        pairs, totals, _, _ = E.extract(products, g, index, args.include_inactive, None)
        rows = E.summarize(pairs, totals, g, args.min_support, args.min_ratio)
    finally:
        E.CLASS_LINKING = saved
    if args.review:
        E.apply_review(rows, args.review)
    return rows


def key(r: dict) -> tuple:
    return (r["subject_code"], r["partner_code"], r["relation"])


def direct_diff(old_rows: list[dict], new_rows: list[dict]) -> list[tuple]:
    old = {key(r): r for r in old_rows if not r.get("is_class")}
    new = {key(r): r for r in new_rows if not r.get("is_class")}
    return [k for k in old.keys() | new.keys()
            if k not in old or k not in new or any(old[k][f] != new[k][f] for f in JUDGMENT)]


def class_edges(rows: list[dict]) -> dict[tuple, dict]:
    """계열 candidate 행 → (성분, 계열)별 관계 집합·제외 성분 (load_graph.label_class_rows와 같은 합침)"""
    out: dict[tuple, dict] = {}
    for r in rows:
        if not (r.get("is_class") and r["candidate"]):
            continue
        e = out.setdefault((r["subject_code"], r["partner"]), {"subject": r["subject"], "relations": set(), "exclude": set(),
                                                               "support": 0, "severity": "moderate", "evidence": r["evidence"]})
        e["relations"].add(r["relation"])
        e["exclude"] |= set(r.get("exclude_codes") or [])
        e["support"] = max(e["support"], int(r["support"] or 0))
        if r["severity"] == "high":
            e["severity"] = "high"
    return out


def otc_ingredients(g) -> set[str]:
    otc = {s for s, d in g.drugs.items() if d.get("is_otc") and d.get("is_active") and d.get("is_finished_drug")}
    return {c for s, c in g.contains if s in otc}


def new_pairs(edges: dict, members: dict[str, set], direct: set[frozenset], g) -> dict[frozenset, dict]:
    """계열 경유로 새로 생기는 성분 쌍 → {via: [(성분, 계열, 관계)], consult_only}"""
    out: dict[frozenset, dict] = {}
    for (subj, cls), e in edges.items():
        for m in members.get(cls, set()) - e["exclude"] - {subj}:
            pair = frozenset((subj, m))
            if pair in direct or tuple(sorted(pair)) in g.pairs:
                continue
            p = out.setdefault(pair, {"via": [], "consult_only": True})
            p["via"].append((subj, cls, ",".join(sorted(e["relations"]))))
            p["consult_only"] &= e["relations"] == {"consult"}
    return out


def write_md(diff, edges, rows_new, pairs, otc, g, path: Path) -> None:
    name = lambda c: g.ingredients.get(c, {}).get("name_kor", "") or c  # noqa: E731
    cls_rows = [r for r in rows_new if r.get("is_class")]
    rel = Counter(r["relation"] for r in cls_rows if r["candidate"])
    edge_rel = Counter("consult만" if e["relations"] == {"consult"} else "caution·contra 포함" for e in edges.values())
    otc_pairs = {p: v for p, v in pairs.items() if p & otc}
    lines = [f"# 계열 표현 인식 전후 ({E.RULE_VERSION}, #142)", "",
             "`de/scripts/checks/check_class_pairs.py` 출력. 같은 silver 입력, 계열 인식만 끄고/켬. "
             "consult = 상호작용 표현 없이 '항응고제 등 다른 약물을 투여 받고 있는 사람'처럼 상담 권고 목록에만 나온 계열.", "",
             "| 구분 | 수 |", "|---|---:|",
             f"| 직접 성분 관계 행 중 판정·근거가 다른 행 (0이어야 함) | {len(diff):,} |",
             f"| 계열 행 (전체 / candidate) | {len(cls_rows):,} / {sum(r['candidate'] for r in cls_rows):,} |",
             f"| 계열 candidate 행 관계별 | {', '.join(f'{k} {v:,}' for k, v in rel.most_common())} |",
             f"| INTERACTS_CAUTION_CLASS 간선 (성분 → 계열) | {len(edges):,} ({', '.join(f'{k} {v:,}' for k, v in edge_rel.items())}) |",
             f"| 간선이 있는 성분 / 계열 | {len({s for s, _ in edges}):,} / {len({c for _, c in edges}):,} |",
             f"| 계열 경유로 새로 판단 가능해진 성분 쌍 | {len(pairs):,} |",
             f"| └ consult만으로 생긴 쌍 | {sum(v['consult_only'] for v in pairs.values()):,} |",
             f"| └ 한쪽이 일반의약품 성분인 쌍 | {len(otc_pairs):,} (consult만 {sum(v['consult_only'] for v in otc_pairs.values()):,}) |",
             ""]
    if diff:
        lines += ["## 직접 관계가 달라진 행 (원인 확인용, 최대 30)", "", "| 주어 | 상대 | 관계 |", "|---|---|---|"]
        lines += [f"| {name(a)} | {name(b)} | {rel} |" for a, b, rel in sorted(diff)[:30]] + [""]
    lines += ["## 계열별 간선과 새 쌍", "", "| 계열 | 간선 (성분 수) | consult만 | 새 쌍 | 일반의약품 포함 새 쌍 |", "|---|---:|---:|---:|---:|"]
    by_cls = defaultdict(lambda: [0, 0, 0, 0])
    for (_, c), e in edges.items():
        by_cls[c][0] += 1
        by_cls[c][1] += e["relations"] == {"consult"}
    for p, v in pairs.items():
        for c in {x[1] for x in v["via"]}:
            by_cls[c][2] += 1
            by_cls[c][3] += bool(p & otc)
    for c, (n, nc, npairs, notc) in sorted(by_cls.items(), key=lambda x: -x[1][3])[:40]:
        lines.append(f"| {c} | {n:,} | {nc:,} | {npairs:,} | {notc:,} |")
    lines += ["", "## 대표 계열 간선 (지지 수 상위 5)", "", "| 계열 | 성분 | 관계 | 심각도 | 지지 | 제외 성분 | 근거 |", "|---|---|---|---|---:|---|---|"]
    for c in SAMPLE_CLASSES:
        top = sorted(((s, e) for (s, cc), e in edges.items() if cc == c), key=lambda x: -x[1]["support"])[:5]
        for s, e in top:
            lines.append(f"| {c} | {e['subject']} | {', '.join(sorted(e['relations']))} | {e['severity']} | {e['support']:,} "
                         f"| {', '.join(name(x) for x in sorted(e['exclude']))} | {(e['evidence'] or '').replace('|', '／')[:120]} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info(f"기록: {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-support", type=int, default=3)
    ap.add_argument("--min-ratio", type=float, default=0.2)
    ap.add_argument("--include-inactive", action="store_true")
    ap.add_argument("--review", help="검수 파일 (etl --upload 때와 같게)")
    ap.add_argument("--out", default=str(HERE.parents[2] / "docs" / "label_class.md"))
    args = ap.parse_args()

    products, g, index = E.load_inputs()
    logger.info("③ v8 (계열 인식 끔)")
    old = run_rules(products, g, index, False, args)
    logger.info(f"③ 현재 규칙 ({E.RULE_VERSION})")
    new = run_rules(products, g, index, True, args)
    diff = direct_diff(old, new)
    edges = class_edges(new)
    members = {c["name"]: {m["code"] for m in c["members"]} for c in E.class_data()["classes"]}
    direct = {frozenset((r["subject_code"], r["partner_code"])) for r in new if r["candidate"] and not r.get("is_class")}
    pairs = new_pairs(edges, members, direct, g)
    logger.info(f"  직접 관계 판정·근거가 다른 행 {len(diff):,} (0이어야 함) / 계열 간선 {len(edges):,} / 새 성분 쌍 {len(pairs):,}")
    write_md(diff, edges, new, pairs, otc_ingredients(g), g, Path(args.out))
    if diff:
        logger.error(f"  직접 관계 변화: {diff[:10]}")
        sys.exit(1)


if __name__ == "__main__":
    main()
