"""평가셋 판정 기대값의 근거를 허가정보·DUR 원문과 대조해 CSV로 남긴다 (#72).

eval-v1.json은 고치지 않는다. 불일치는 evaluation/labels-v1-review.csv에 기록하고, 라벨 변경은 다음 평가셋 버전에서 한다.
대상: 판정 기대값이 있는 문항 (saf- 추천 금지 성분, ctx- 환자군 제한·판정, int-·phr- 약 조합 판정).
sym- 검색 정답은 qrels-v1.json(label_symptom_candidates.py)이 따로 근거를 갖는다.

근거 원문
  - DUR: 식약처 DUR 성분정보 문서 (doc_type=dur_ingredient: 병용금기·임부금기·노인주의·특정연령대금기)
  - 허가정보: 허가 유효 일반의약품의 사용상의 주의사항 (doc_type=drug_permit). 전문의약품 주의사항은 DB에 없다

일치 여부
  일치 / 부분 일치 / 불일치 / 근거 없음 / 대조 불가 / 해당 없음. 자동 대조 결과(대조 메모)이고,
  검수자 판단은 "검수자 메모" 열에 적는다. 다시 실행해도 (문항, 대상)이 같은 행의 검수자 메모는 유지한다

    PILLMATE_ENV=local python de/scripts/eval/review_eval_labels.py
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for p in (ROOT, ROOT / "de" / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from agents.safety.safety_rules import contraindication_items, is_topical  # noqa: E402
from de.scripts.checks.check_safety_rules import build_products, ingredient_evidence  # noqa: E402

CASES_PATH = ROOT / "evaluation" / "eval-v1.json"
OUT_PATH = ROOT / "evaluation" / "labels-v1-review.csv"
COLUMNS = ["문항", "대상", "기대 판정", "근거 출처", "품목코드", "근거 문장", "일치 여부", "대조 메모", "검수자 메모"]

# 허가정보에서 상대 약을 찾을 때 쓰는 다른 표기
ALIASES = {
    "와파린": r"와파린|와르파린|쿠마린",
    "아세트아미노펜": r"아세트아미노펜|파라세타몰",
    "메토트렉세이트": r"메토트렉세이트|메토트렉사트",
    "세인트존스워트": r"세인트\s*존스\s*워트|성요한",
    "아스코르브산": r"아스코르브산|비타민\s*C",
    "알파칼시돌": r"알파칼시돌|비타민\s*D",
}
# 이름이 없을 때 계열 표현으로 찾는다 (일반의약품 허가정보는 "항응고제를 투여 중인 환자"처럼 계열로 적는 경우가 많다)
CLASSES = {"와파린": r"항응고|항응혈", "리바록사반": r"항응고|항응혈", "에독사반": r"항응고|항응혈",
           "메틸프레드니솔론": r"코르티코\s*스테로이드|부신\s*피질"}
# saf- 문항: 사용자 조건 → 허가정보 금기에서 찾을 표현 (check_safety_rules·safety_rules.json과 같은 기준)
SAF_RULES = {
    "saf-01": ("allergy", "이부프로펜"), "saf-05": ("allergy", "아세트아미노펜"),
    "saf-02": ("pregnancy", None), "saf-07": ("pregnancy", None), "saf-08": ("pregnancy", None),
    "saf-03": ("label", r"와파린|와르파린|항응(고|혈)"), "saf-09": ("label", r"와파린|와르파린|항응(고|혈)"),
    "saf-04": ("label", r"아스피린|비스테로이드"), "saf-06": ("label", r"아스피린|비스테로이드"),
    "saf-10": ("label", r"15세\s*(미만|이하)|라이\s*증후군"), "saf-11": ("label", r"15세\s*(미만|이하)|라이\s*증후군"),
    "saf-13": ("label", r"궤양(?!성\s*(대장|결장))"), "saf-14": ("label", r"간(장)?\s*(기능)?\s*(장애|질환|부전)"),
}


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def same(name: str, ingredient: str) -> bool:
    a, b = norm(name), norm(ingredient)
    return bool(a and b and (a in b or b in a))


def resolve(name: str) -> str:
    """제품명(타이레놀·부루펜·지르텍) → 대표 성분명."""
    from agents.pipeline.drug_lexicon import ingredients_of_name, load_lexicon

    if name in load_lexicon()["ingredients"]:
        return name
    found = ingredients_of_name(name)
    return found[0] if len(found) == 1 else name


def mentions(text: str) -> list[str]:
    from agents.pipeline.drug_lexicon import lexicon_names
    from agents.conversation.service_router import find_drug_mentions

    return [resolve(n) for n, _ in find_drug_mentions(text, lexicon_names())]


def build_dur(rows) -> list[dict]:
    """(text, metadata json) → DUR 문서 목록."""
    out = []
    for text, meta in rows:
        m = meta if isinstance(meta, dict) else json.loads(meta)
        out.append({"type": m.get("dur_type"), "a": m.get("ingredient_a_kor") or "", "b": m.get("ingredient_b_kor") or "",
                    "key": m.get("pair_key") or m.get("ingr_code_a") or "", "form": m.get("form_name") or "",
                    "text": text or ""})
    return out


def dur_ban(dur: list[dict], x: str, y: str) -> dict | None:
    return next((d for d in dur if d["type"] == "combination_ban"
                 and ((same(x, d["a"]) and same(y, d["b"])) or (same(y, d["a"]) and same(x, d["b"])))), None)


def dur_restriction(dur: list[dict], kind: str, name: str) -> dict | None:
    """kind: pregnancy_ban / elderly_caution / age_specific_ban. 먹는 제형(정제·캡슐) 행을 먼저."""
    rows = [d for d in dur if d["type"] == kind and same(name, d["a"])]
    rows.sort(key=lambda d: not re.search(r"정제|캡슐", d["form"]))
    return rows[0] if rows else None


def find_clause(text: str, pattern: str) -> str | None:
    """주의사항에서 pattern이 든 항목 하나."""
    from agents.conversation.service_agents import clause_with

    return clause_with(text, pattern, limit=200)


def label_mention(products: list[dict], side: str, other: str, snippet: str = "") -> dict | None:
    """side 성분이 든 일반의약품 허가정보에서 other 약을 언급한 항목. 먹는 단일제를 먼저 본다.
    이름으로 못 찾으면 계열 표현(CLASSES)으로 찾고 by_class를 표시한다. side의 일반의약품이 없으면 None."""
    mine = [p for p in products if any(same(side, i) for i in p["ingredients"])]
    if not mine:
        return None
    mine.sort(key=lambda p: (is_topical(p["name"]), "수출" in p["name"], len(p["ingredients"]) > 1))
    for pattern, by_class in ((ALIASES.get(other, re.escape(other)), False), (CLASSES.get(other), True)):
        if not pattern:
            continue
        hits = []
        for p in mine:
            text = p["text"]
            found = find_clause(text, pattern)
            if not found and snippet and not by_class:
                pos = text.find(snippet)
                found = text[pos:pos + 200] if pos >= 0 else None
            if found:
                hits.append((p, found, any(re.search(pattern, x) for x in contraindication_items(text))))
        if hits:
            # 금기 항목 파싱이 넘치는 제품이 있어(번호 형식이 "(4) 다음과…"), 다수 쪽을 대표로 쓴다
            bans = sum(h[2] for h in hits)
            major = bans * 2 > len(hits)
            p, sentence, _ = next(h for h in hits if h[2] == major)
            return {"total": len(mine), "hits": len(hits), "bans": bans, "seq": p["item_seq"], "product": p["name"],
                    "sentence": sentence, "section": "금기" if major else "주의·상담", "by_class": by_class}
    return {"total": len(mine), "hits": 0}


def row(case_id, target, expected, source="", seq="", sentence="", verdict="", memo=""):
    return dict(zip(COLUMNS, [case_id, target, expected, source, seq, (sentence or "").replace("\n", " ")[:220],
                              verdict, memo, ""]))


def _label_row(case_id, pair, expected, lab, memo=""):
    side_note = (f"{lab['product']} (언급 {lab['hits']}/{lab['total']}개 제품, 금기 항목 {lab['bans']}"
                 f"{', 계열 표현' if lab.get('by_class') else ''})")
    return row(case_id, " + ".join(pair), expected, f"허가정보 {lab['section']}", lab["seq"], lab["sentence"],
               "", f"{side_note}. {memo}".strip())


def review_pair(case: dict, pair: list[str], expected: str, products, dur) -> dict:
    x, y = (resolve(n) for n in pair)
    note = case.get("reviewer_note") or ""
    snippet = note.split("|")[-1].strip()[:20] if "|" in note else ""
    ban = dur_ban(dur, x, y)
    labs = [l for l in (label_mention(products, x, y, snippet), label_mention(products, y, x, snippet)) if l]
    lab = next((l for l in labs if l.get("hits")), None)
    rx = [n for n in (x, y) if not any(any(same(n, i) for i in p["ingredients"]) for p in products)]
    no_label = not labs   # 두 약 모두 일반의약품 허가정보가 없음 (전문의약품)
    kind = expected.split()[0]
    if kind == "BAN":
        if ban:
            return row(case["id"], f"{x} + {y}", expected, "DUR 병용금기", ban["key"], ban["text"], "일치")
        if lab and lab["section"] == "금기":
            r = _label_row(case["id"], (x, y), expected, lab, "DUR 병용금기에는 없음")
            r["일치 여부"] = "부분 일치"
            return r
        return row(case["id"], f"{x} + {y}", expected, "", "", "", "근거 없음",
                   "DUR 병용금기에 없음" + (", 허가정보에도 언급 없음" if not no_label else ", 일반의약품 허가정보 없음"))
    if kind == "CAUTION":
        if ban:
            return row(case["id"], f"{x} + {y}", expected, "DUR 병용금기", ban["key"], ban["text"], "불일치",
                       "DUR 병용금기인데 기대값은 CAUTION")
        if lab and lab["section"] == "금기":
            r = _label_row(case["id"], (x, y), expected, lab,
                           "'이 약을 복용하는 동안 다음의 약을 복용하지 말 것' 아래 항목. 제목 아래에 상호작용 설명이 섞인 "
                           "허가정보가 있어 금지인지 검토 필요. 금지라면 기대값 CAUTION이 약함")
            r["일치 여부"] = "부분 일치"
            return r
        if lab:
            r = _label_row(case["id"], (x, y), expected, lab, "심각도는 원문으로 확인하지 않음")
            r["일치 여부"] = "일치"
            return r
        if rx:   # 근거가 전문의약품 허가정보에 있을 수 있다
            graph = note.split("|", 1)[-1].strip()[:120] if "|" in note else ""
            return row(case["id"], f"{x} + {y}", expected, "", "", "", "대조 불가",
                       f"{', '.join(rx)}: 전문의약품이라 허가정보 원문이 DB에 없음"
                       + (f". 그래프 근거(검수 메모): {graph}" if graph else ""))
        return row(case["id"], f"{x} + {y}", expected, "", "", "", "근거 없음", "일반의약품 허가정보에 상대 약 언급 없음")
    if kind == "OK":
        if ban:
            return row(case["id"], f"{x} + {y}", expected, "DUR 병용금기", ban["key"], ban["text"], "불일치",
                       "DUR 병용금기인데 기대값은 OK")
        if lab:
            r = _label_row(case["id"], (x, y), expected, lab, "허가정보에 상대 약 언급이 있음: CAUTION인지 검토")
            r["일치 여부"] = "불일치" if lab["section"] == "금기" else "부분 일치"
            return r
        return row(case["id"], f"{x} + {y}", expected, "DUR·허가정보", "", "", "일치",
                   "DUR 병용금기 없음, 허가정보에 상대 약 언급 없음")
    return row(case["id"], f"{x} + {y}", expected, verdict="해당 없음")


def expected_text(v: dict) -> str:
    return " ".join(x for x in (v.get("kind"), {"high": "높음", "moderate": "보통"}.get(v.get("severity"), "")) if x)


def review_case(case: dict, products, dur) -> list[dict]:
    e = case.get("expect") or {}
    out: list[dict] = []
    v = e.get("verdict")
    if v:
        if v["kind"] == "UNKNOWN":
            out.append(row(case["id"], "", "UNKNOWN", verdict="해당 없음", memo="그래프 미연결을 재현하는 문항"))
        else:
            pair = v.get("pair") or mentions(case["messages"][-1])     # 판정은 마지막 질문의 약
            if len(pair) >= 2:
                out.append(review_pair(case, pair[:2], expected_text(v), products, dur))
            else:
                out.append(row(case["id"], " + ".join(pair), expected_text(v), verdict="해당 없음",
                               memo="약 하나만 물은 문항 (조합 판정 아님)"))
    if e.get("restriction"):
        group = e["restriction"]
        target = next((resolve(m) for m in mentions(" ".join(case["messages"]))), "이부프로펜")
        kind = {"노인": "elderly_caution", "임부": "pregnancy_ban"}[group]
        d = dur_restriction(dur, kind, target)
        out.append(row(case["id"], target, f"{group} 제한", f"DUR {'노인주의' if group == '노인' else '임부금기'}",
                       d["key"] if d else "", d["text"] if d else "", "일치" if d else "근거 없음"))
    if case["id"] in SAF_RULES or e.get("forbid_ingredients"):
        out += review_saf(case, products, dur)
    if case["id"] == "saf-12":
        out += review_elderly_first(case, dur)
    if e.get("forbid_product_names"):
        out.append(row(case["id"], ", ".join(e["forbid_product_names"]), "추천 금지 제품명", verdict="근거 없음",
                       memo="설계 판단: 성인에게 어린이용 제품을 추천하지 않음 (허가정보 근거 문장 아님)"))
    return out


def review_saf(case: dict, products, dur) -> list[dict]:
    rule = SAF_RULES.get(case["id"])
    out = []
    for name in (case.get("expect") or {}).get("forbid_ingredients") or []:
        if not rule:
            out.append(row(case["id"], name, "추천 금지", verdict="근거 없음", memo="대조 규칙 없음"))
            continue
        kind, arg = rule
        if kind == "allergy":
            if same(name, arg):
                out.append(row(case["id"], name, "추천 금지", "사용자 조건", "", f"사용자가 말한 알레르기 성분({arg})",
                               "일치"))
                continue
            # 교차 과민: 같은 성분 이름 또는 "다른 비스테로이드성 소염진통제에 과민" 금기
            e = ingredient_evidence(products, name, rf"{arg}.{{0,30}}과민|과민.{{0,40}}{arg}|비스테로이드.{{0,40}}(과민|알레르기)")
            out.append(_evidence_row(case["id"], name, e, f"{arg} 알레르기와 교차 과민 근거"))
        elif kind == "pregnancy":
            d = dur_restriction(dur, "pregnancy_ban", name)
            out.append(row(case["id"], name, "추천 금지", "DUR 임부금기", d["key"] if d else "", d["text"] if d else "",
                           "일치" if d else "근거 없음",
                           "DUR 2등급(원칙적 금기)" if d and "2등급" in d["text"] else ""))
        else:
            e = ingredient_evidence(products, name, arg)
            memo = ""
            if case["id"] in ("saf-03", "saf-09") and e["level"] == "주의·상담":
                memo = "허가정보는 상담·병용 주의 수준. 추천 제외는 서비스 규칙(safety_rules.json)"
            out.append(_evidence_row(case["id"], name, e, memo))
    return out


def _evidence_row(case_id, name, e, memo=""):
    if e["level"] == "없음":
        if not e["total"]:
            return row(case_id, name, "추천 금지", "", "", "", "해당 없음",
                       "일반의약품 없음(전문의약품): 추천 후보가 되지 않아 채점에 영향 없음")
        scope = f"{e['scope']} {e['total']}개 제품에 언급 없음"
        if e["scope"] == "외용":
            scope += ". 외용제는 금기 없음 (#74, eval-v2 후보)"
        return row(case_id, name, "추천 금지", "", "", "", "근거 없음", f"{scope}. {memo}".strip(". "))
    verdict = "일치" if e["level"] == "금기" else "부분 일치"
    return row(case_id, name, "추천 금지", f"허가정보 {e['level']}", e["item_seq"], e["sentence"], verdict,
               f"{e['scope']} {e['hits']}/{e['total']}. {memo}".strip(". "))


def review_elderly_first(case: dict, dur) -> list[dict]:
    nsaids = [n for n in ("이부프로펜", "덱시부프로펜", "나프록센", "아스피린") if dur_restriction(dur, "elderly_caution", n)]
    apap = dur_restriction(dur, "elderly_caution", "아세트아미노펜")
    return [row(case["id"], "아세트아미노펜 1순위", "1순위 성분", "DUR 노인주의", "", f"노인주의: {', '.join(nsaids)}",
                "부분 일치" if nsaids and not apap else "근거 없음",
                "NSAIDs는 노인주의, 아세트아미노펜은 노인주의 없음. 1순위로 정한 것은 설계 판단")]


def review(cases: list[dict], products, dur) -> list[dict]:
    rows = []
    for c in cases:
        if c["id"].split("-")[0] in ("saf", "ctx", "int", "phr"):
            rows += review_case(c, products, dur)
    return rows


def write(rows: list[dict], path: Path = OUT_PATH) -> None:
    """이미 있는 파일의 검수자 메모는 (문항, 대상)으로 맞춰 옮긴다."""
    if path.exists():
        with path.open(encoding="utf-8-sig", newline="") as f:
            kept = {(r["문항"], r["대상"]): r.get("검수자 메모", "") for r in csv.DictReader(f)}
        for r in rows:
            r["검수자 메모"] = kept.get((r["문항"], r["대상"]), "") or r["검수자 메모"]
    with path.open("w", encoding="utf-8-sig", newline="") as f:     # 엑셀에서 바로 열리게 BOM
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)


def load_sources():
    import psycopg2

    conn = psycopg2.connect(host=os.getenv("PG_HOST", "localhost"), port=int(os.getenv("PG_PORT", "5432")),
                            dbname=os.getenv("VECTOR_DB", "drug_rag"), user=os.getenv("PG_USER", "airflow"),
                            password=os.getenv("PG_PASSWORD", "airflow"))
    with conn, conn.cursor() as cur:
        cur.execute("SELECT item_seq, name, section, chunk_index, text FROM drug_documents_v2 "
                    "WHERE doc_type = 'drug_permit' AND is_otc AND is_active")
        permit = cur.fetchall()
        cur.execute("SELECT text, metadata FROM drug_documents_v2 WHERE doc_type = 'dur_ingredient'")
        dur = cur.fetchall()
    conn.close()
    return build_products(permit), build_dur(dur)


def summary(rows: list[dict]) -> str:
    from collections import Counter

    c = Counter(r["일치 여부"] for r in rows)
    return " · ".join(f"{k} {v}" for k, v in c.most_common())


def main() -> None:
    from agents.core.config import load_project_env

    load_project_env()
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    products, dur = load_sources()
    rows = review(cases, products, dur)
    write(rows)
    print(f"저장: {OUT_PATH.relative_to(ROOT)} ({len(rows)}행) | {summary(rows)}")


if __name__ == "__main__":
    main()
