"""
[확인] 전문의약품 허가정보 수집 범위와 병용 주의 문항 근거 원문 대조 (#140)

목적
  2단계(#72)에서 병용 주의 문항 중 전문의약품 쪽 근거를 원문과 대조하지 못했다.
  허가정보 수집(collect_drug_permit_api.py)은 일반/전문 구분 없이 전체를 받고,
  상호작용 추출(etl_label_interaction.py)도 전문의약품 문서를 rx로 따로 센다.
  같은 silver 입력으로
    ① 수집 범위: 구분(일반/전문)별 제품·유효 완제·주의사항·ATC·성분 연결 수
    ② 그래프 Drug 노드의 구분별 ATC 보유 수 (--graph, Neo4j 필요)
    ③ 평가셋 병용 주의(CAUTION) 문항: 추출 행(관계·심각도·지지 rx/otc)과 기대값,
       근거 문장이 근거 제품 주의사항 원문에 있는지와 그 조항 제목
  을 docs/rx_permit.md에 기록한다. 데이터·규칙은 바꾸지 않는다.

사용법 (de/scripts/checks 에서, etl 업로드와 같은 옵션으로)
  python check_rx_permit.py --review ../etl/review_top.csv [--graph]
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from loguru import logger

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "etl"))
sys.path.insert(0, str(ROOT))
import etl_label_interaction as E  # noqa: E402

KINDS = ("일반의약품", "전문의약품")
TARGETS = {"int-23", "int-24", "int-37", "int-41", "int-42", "int-43", "int-44"}   # #72에서 원문 대조 못 한 문항
ATC7_RE = re.compile(r"^[A-Z]\d{2}[A-Z]{2}\d{2}$")
SPACE_RE = re.compile(r"\s+")


def squash(text: str) -> str:
    """원문 대조용: 맞춤법 통일 → 표 칸 표시 제거 → 공백 모두 제거 (근거는 tidy_evidence를 거친 문장)"""
    t = E.normalize_spelling(text or "")
    t = E.TABLE_MARK_RE.sub(" ", t)
    return SPACE_RE.sub("", t)


def kind_of(m: dict) -> str:
    return "전문의약품" if "전문" in (m.get("etc_otc") or "") else "일반의약품"


def coverage(products: list[dict], g) -> dict:
    with_ingr = {seq for seq, _ in g.contains}
    c: dict[str, Counter] = {k: Counter() for k in KINDS}
    for p in products:
        m = p.get("metadata", {})
        seq = m.get("item_seq")
        if not seq:
            continue
        k = c[kind_of(m)]
        k["제품"] += 1
        if not (m.get("is_active") and m.get("is_finished_drug")):
            continue
        k["유효 완제"] += 1
        k["주의사항 있음"] += bool((p.get("sections") or {}).get("caution"))
        atc = (m.get("atc_code") or "").strip()
        k["ATC 있음"] += bool(atc)
        k["ATC 7자리"] += bool(ATC7_RE.match(atc.split(",")[0].strip())) if atc else 0
        k["성분 연결"] += seq in with_ingr
    return c


def graph_atc() -> list[dict] | None:
    """load_graph import가 config/.env를 override=True로 읽어 두므로, local이면 .env.local로 다시 덮는다"""
    import os

    from dotenv import load_dotenv

    from agents.core.config import LOCAL_ENV_FILE
    if os.getenv("PILLMATE_ENV", "").strip().lower() == "local" and LOCAL_ENV_FILE.is_file():
        load_dotenv(LOCAL_ENV_FILE, override=True)
    from graph_tools import DrugGraph
    try:
        with DrugGraph() as graph:
            return graph._run(
                "MATCH (d:Drug) WHERE d.is_active AND coalesce(d.is_finished_drug, true) "
                "RETURN d.etc_otc AS kind, count(*) AS n, "
                "sum(CASE WHEN coalesce(d.atc_code, '') <> '' THEN 1 ELSE 0 END) AS atc "
                "ORDER BY kind")
    except Exception as e:                 # 그래프가 안 떠 있어도 silver 결과는 기록
        logger.error(f"그래프 조회 실패, 그래프 표 생략: {e}")
        return None


def caution_cases() -> list[dict]:
    path = sorted((ROOT / "evaluation").glob("eval-v*.json"))[-1]
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data if isinstance(data, list) else (data.get("items") or data.get("cases") or [])
    out = []
    for it in items:
        v = (it.get("expect") or {}).get("verdict") or {}
        if it.get("category") == "interaction" and v.get("kind") == "CAUTION" and v.get("pair"):
            out.append(it)
    logger.info(f"평가셋 {path.name}: 병용 주의 문항 {len(out)}개")
    return out


def names(name: str, products: dict) -> list[str]:
    """제품명(타이레놀)이면 사전의 성분, 아니면 그 이름"""
    return products.get(name) or [name]


def find_row(rows: list[dict], a: str, b: str, lexicon: dict | None = None) -> dict | None:
    """두 방향 candidate 행 중 검수 O → 지지 수 많은 것. 쌍 이름이 제품명이면 성분으로"""
    lex = lexicon or {}
    pairs = [(x, y) for x in names(a, lex) for y in names(b, lex)]
    hit = [r for r in rows if r["candidate"] and any(
           (r["subject"].startswith(x) and r["partner"].startswith(y))
           or (r["subject"].startswith(y) and r["partner"].startswith(x)) for x, y in pairs)]
    if not hit:
        return None
    return max(hit, key=lambda r: (r.get("reviewed") == "O", int(r["support"] or 0)))


def locate(evidence: str, caution: str) -> tuple[bool, str]:
    """근거 문장이 원문 어느 조항에 있는지. 잘린 근거('…')는 조각마다 찾는다"""
    parts = [squash(x) for x in evidence.split("…") if len(squash(x)) >= 15]
    if not parts:
        return False, ""
    for title, body in E.split_articles(caution):
        sb = squash(body)
        if all(x in sb for x in parts):
            return True, title or "(제목 없음)"
    return all(x in squash(caution) for x in parts), "(조항 경계 걸침)"


def check_cases(cases: list[dict], rows: list[dict], products: list[dict]) -> list[dict]:
    by_seq = {p["metadata"]["item_seq"]: p for p in products if p.get("metadata", {}).get("item_seq")}
    lexicon = json.loads((ROOT / "data" / "drug_lexicon.json").read_text(encoding="utf-8")).get("products", {})
    out = []
    for it in cases:
        v = it["expect"]["verdict"]
        a, b = v["pair"]
        r = find_row(rows, a, b, lexicon)
        res = {"id": it["id"], "pair": f"{a} + {b}", "expect": v.get("severity", ""),
               "target": it["id"] in TARGETS, "row": r}
        if r:
            p = by_seq.get(r["evidence_seq"]) or {}
            m = p.get("metadata", {})
            found, title = locate(r["evidence"], (p.get("sections") or {}).get("caution") or "")
            res.update(ev_name=m.get("name", ""), ev_kind=kind_of(m) if m else "", found=found, title=title,
                       same_seq=r["evidence_seq"] in (it.get("evidence_seq") or []))
        out.append(res)
    return out


def same_sev(x: dict) -> bool:
    """기대 심각도가 없는 문항(int-07)은 비교하지 않음"""
    return not x["expect"] or x["row"]["severity"] == x["expect"]


def write_md(cov: dict, gatc: list[dict] | None, results: list[dict], path: Path) -> None:
    cell = lambda t: (t or "").replace("|", "／")[:160]  # noqa: E731
    lines = ["# 전문의약품 허가정보 수집 범위와 병용 주의 근거 원문 대조 (#140)", "",
             f"`de/scripts/checks/check_rx_permit.py` 출력. silver 허가정보·상호작용 추출({E.RULE_VERSION}) 그대로, "
             "데이터·규칙 변경 없음.", "", "## 수집 범위 (silver/drugs/drug_permit)", "",
             "| 구분 | 제품 | 유효 완제 | 주의사항 있음 | ATC 있음 | ATC 7자리 | 성분 연결 |", "|---|---:|---:|---:|---:|---:|---:|"]
    for k in KINDS:
        c = cov[k]
        lines.append(f"| {k} | {c['제품']:,} | {c['유효 완제']:,} | {c['주의사항 있음']:,} | {c['ATC 있음']:,} "
                     f"| {c['ATC 7자리']:,} | {c['성분 연결']:,} |")
    lines.append("\n주의사항·ATC·성분 연결은 유효 완제 기준.")
    if gatc is not None:
        lines += ["", "## 그래프 Drug 노드 (유효 완제)", "", "| 구분 | 노드 | ATC 있음 |", "|---|---:|---:|"]
        lines += [f"| {r['kind'] or '미상'} | {r['n']:,} | {r['atc']:,} |" for r in gatc]
    lines += ["", "## 병용 주의 문항 근거 원문 대조", "",
              "지지 rx·otc = 근거 성분을 주어로 하는 단일제 중 상대 성분을 적은 문서 수 / 주의사항 있는 단일제 수. "
              "원문 = 근거 문장이 근거 제품 주의사항에 그대로 있는지(공백·맞춤법 통일 후). "
              "★ = #72에서 전문의약품 쪽 근거를 대조하지 못한 문항.", "",
              "| 문항 | 쌍 | 기대 | 추출 (주어 → 상대) | 지지 rx | 지지 otc | 검수 | 근거 제품 | 원문 | 조항 | 근거 문장 |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in results:
        r = x["row"]
        mark = " ★" if x["target"] else ""
        if not r:
            lines.append(f"| {x['id']}{mark} | {x['pair']} | {x['expect'] or '-'} | (candidate 없음) | | | | | ✗ | | |")
            continue
        sev = r["severity"] + ("" if same_sev(x) else " ≠")
        lines.append(f"| {x['id']}{mark} | {x['pair']} | {x['expect'] or '-'} | {r['subject']} → {r['partner']} {sev} "
                     f"| {r['rx']} | {r['otc']} | {r.get('reviewed') or ''} | {x['ev_name']} ({x['ev_kind']}, "
                     f"{r['evidence_seq']}{'' if x['same_seq'] else ', 평가셋과 다름'}) | {'✓' if x['found'] else '✗'} "
                     f"| {cell(x['title'])[:40]} | {cell(r['evidence'])} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info(f"기록: {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-support", type=int, default=3)
    ap.add_argument("--min-ratio", type=float, default=0.2)
    ap.add_argument("--include-inactive", action="store_true")
    ap.add_argument("--review", help="검수 파일 (etl --upload 때와 같게)")
    ap.add_argument("--graph", action="store_true", help="Neo4j Drug 노드 ATC 보유 수도 기록")
    ap.add_argument("--out", default=str(ROOT / "docs" / "rx_permit.md"))
    args = ap.parse_args()

    products, g, index = E.load_inputs()
    cov = coverage(products, g)
    for k in KINDS:
        logger.info(f"  {k}: " + ", ".join(f"{n} {v:,}" for n, v in cov[k].items()))
    logger.info(f"③ 상호작용 추출 ({E.RULE_VERSION})")
    pairs, totals, _, _ = E.extract(products, g, index, args.include_inactive, None)
    rows = E.summarize(pairs, totals, g, args.min_support, args.min_ratio)
    if args.review:
        E.apply_review(rows, args.review)
    results = check_cases(caution_cases(), rows, products)
    bad = [x["id"] for x in results if not x["row"] or not x["found"] or not same_sev(x)]
    logger.info(f"  병용 주의 문항 {len(results)}개 중 candidate 없음·원문 없음·심각도 다름 {len(bad)}개 {bad}")
    write_md(cov, graph_atc() if args.graph else None, results, Path(args.out))


if __name__ == "__main__":
    main()
