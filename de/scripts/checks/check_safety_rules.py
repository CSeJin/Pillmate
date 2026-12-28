"""data/safety_rules.json의 성분마다 허가정보 금기 근거를 대조한다 (#63, #69, #74).

허가 유효 일반의약품 전체의 허가정보(drug_permit)를 읽어 성분별 근거 제품 수·대표 문장을 만든다.
성분마다 근거 문장이나 keep_reasons(유지 사유)가 있어야 하고, 둘 다 없으면 종료 코드 1.

실행: PILLMATE_ENV=local python de/scripts/checks/check_safety_rules.py [--write]
      --write: docs/safety_rules_evidence.md 갱신
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

OUT_PATH = ROOT / "docs" / "safety_rules_evidence.md"

from agents.safety.safety_rules import contraindication_items, is_topical  # noqa: E402


def ingredient_evidence(products: list[dict], name: str, keywords: str) -> dict:
    """성분 하나의 근거. 경구 단일제를 우선 보고, 없으면 경구 전체 → 외용 순으로 본다.
    products: {item_seq, name, ingredients, text}"""
    mine = [p for p in products if any(name in i for i in p["ingredients"])]
    oral = [p for p in mine if not is_topical(p["name"])]
    base, scope = [p for p in oral if len(p["ingredients"]) == 1], "경구 단일제"
    if not base:
        base, scope = (oral, "경구 복합제") if oral else (mine, "외용")

    def first(items):
        return next((x for x in items if re.search(keywords, x)), None)

    contra = [(p, s) for p in base if (s := first(contraindication_items(p["text"])))]
    if contra:
        p, sentence = contra[0]
        return {"level": "금기", "scope": scope, "hits": len(contra), "total": len(base),
                "item_seq": p["item_seq"], "sentence": sentence}
    mention = [p for p in base if re.search(keywords, p["text"])]
    if mention:
        text = mention[0]["text"]
        found = re.search(keywords, text)
        return {"level": "주의·상담", "scope": scope, "hits": len(mention), "total": len(base),
                "item_seq": mention[0]["item_seq"],
                "sentence": "… " + text[max(0, found.start() - 60):found.end() + 80] + " …"}
    return {"level": "없음", "scope": scope, "hits": 0, "total": len(base), "item_seq": "", "sentence": ""}


def topical_rows(products: list[dict], rule: dict) -> list[str]:
    """topical=label 규칙: 외용제를 제품 허가정보 금기 항목으로 판정한 결과 (#74)."""
    rows = []
    for name in rule["ingredients"]:
        mine = [p for p in products if is_topical(p["name"]) and any(name in i for i in p["ingredients"])]
        if not mine:
            continue
        items = {p["item_seq"]: contraindication_items(p["text"]) for p in mine}
        blocked = [p for p in mine if any(re.search(rule["evidence"], x) for x in items[p["item_seq"]])]
        unknown = [p for p in mine if not items[p["item_seq"]]]
        ex = blocked[0] if blocked else None
        sentence = next(x for x in items[ex["item_seq"]] if re.search(rule["evidence"], x))[:120] if ex else ""
        rows.append(f"| {name} | {len(mine)} | {len(blocked)} | {len(unknown)} | "
                    f"{len(mine) - len(blocked) - len(unknown)} | {ex['item_seq'] if ex else ''} | {sentence.replace('|', '/')} |")
    return rows


def load_products() -> list[dict]:
    """PostgreSQL의 허가 유효 일반의약품 허가정보."""
    import psycopg2

    conn = psycopg2.connect(host=os.getenv("PG_HOST", "localhost"), port=int(os.getenv("PG_PORT", "5432")),
                            dbname=os.getenv("VECTOR_DB", "drug_rag"), user=os.getenv("PG_USER", "airflow"),
                            password=os.getenv("PG_PASSWORD", "airflow"))
    with conn, conn.cursor() as cur:
        cur.execute("SELECT item_seq, name, section, chunk_index, text FROM drug_documents_v2 "
                    "WHERE doc_type = 'drug_permit' AND is_otc AND is_active")
        rows = cur.fetchall()
    conn.close()
    return build_products(rows)


def build_products(rows) -> list[dict]:
    docs: dict = {}
    for item_seq, name, section, chunk, text in rows:
        d = docs.setdefault(item_seq, {"name": name, "summary": {}, "caution": {}})
        if section in ("summary", "caution"):
            d[section][int(chunk or 0)] = text or ""
    out = []
    for item_seq, d in sorted(docs.items()):
        found = re.search(r"주성분:\s*([^|]*)", d["summary"].get(0, ""))
        ingredients = [re.sub(r"\s+", "", x) for x in (found.group(1).split(",") if found else []) if x.strip()]
        body = " ".join(re.sub(r"^약품명: .*? \| 주의사항:\s*", "", d["caution"][i]) for i in sorted(d["caution"]))
        out.append({"item_seq": item_seq, "name": d["name"], "ingredients": ingredients, "text": body})
    return out


def report(products: list[dict]) -> tuple[str, list[str]]:
    """(마크다운, 근거도 유지 사유도 없는 '규칙: 성분')"""
    from agents.safety.safety_rules import load_keep_reasons, load_rules

    reasons = load_keep_reasons()
    lines = ["# 추천 제외 규칙의 허가정보 근거 (#69)", "",
             f"`de/scripts/checks/check_safety_rules.py --write`로 생성. 대상: 허가 유효 일반의약품 {len(products):,}건.", "",
             "- 금기: '복용하지 말 것' 항목에 있음 / 주의·상담: 그 밖의 주의사항에만 있음",
             "- 제품: 근거 문장이 있는 제품 수 / 대조한 제품 수"]
    missing: list[str] = []
    for rule in load_rules():
        lines += ["", f"## {rule['label']}", "", "| 성분 | 구분 | 범위 | 제품 | 품목코드 | 근거 문장 · 유지 사유 |",
                  "|---|---|---|---|---|---|"]
        for name in rule["ingredients"]:
            e = ingredient_evidence(products, name, rule["evidence"])
            reason = reasons.get(name, "")
            if e["level"] == "없음" and not reason:
                missing.append(f"{rule['label']}: {name}")
            sentence = e["sentence"][:160].replace("|", "/") if e["sentence"] else f"유지: {reason}"
            lines.append(f"| {name} | {e['level']} | {e['scope'] if e['total'] else '일반의약품 없음'} "
                         f"| {e['hits']}/{e['total']} | {e['item_seq']} | {sentence} |")
        if rule.get("topical") == "label":
            lines += ["", "외용제는 제품마다 허가정보 금기 항목으로 판정한다 (금기 확인 불가도 제외).", "",
                      "| 성분 | 외용제 | 제외(금기) | 제외(확인 불가) | 추천 가능 | 품목코드 | 금기 문장 |",
                      "|---|---|---|---|---|---|---|", *topical_rows(products, rule)]
    return "\n".join(lines) + "\n", missing


def main() -> None:
    from agents.core.config import load_project_env

    load_project_env()   # config/.env* → 환경 변수 (PILLMATE_ENV=local이면 .env.local 먼저)
    text, missing = report(load_products())
    if "--write" in sys.argv:
        OUT_PATH.write_text(text, encoding="utf-8", newline="\n")
        print(f"저장: {OUT_PATH.relative_to(ROOT)}")
    else:
        print(text)
    if missing:
        print("근거·유지 사유 없음:", ", ".join(missing))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
