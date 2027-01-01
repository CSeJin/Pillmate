"""
[PIPELINE] Neo4j → 약 이름 사전 (data/drug_lexicon.json)
=====
라우터와 정보 추출기가 같은 약 이름 사전을 쓰도록, 그래프에서 제품명·성분명·별칭을 뽑는다 (#22).
전문의약품도 넣는다 (사용자가 복용약으로 말하기 때문, 평가 int-03 실데나필·니트로글리세린).

사전 구조 (별칭 → 그래프 성분명 목록)
  ingredients  "와파린" → ["와파린나트륨"]          성분명, 영문명, 염(나트륨·염산염 등)을 뗀 이름
               영문명은 소문자 키 하나에 대표 성분 1개 (#71). DUR 성분(in_dur)의 영문명만 쓴다:
               허가정보 성분의 영문명은 성분 순서가 어긋나 있다("ibuprofen" → 작약가루, load_graph.name_index와 같은 이유).
               DUR 성분 중에서도 겹치면 제품이 가장 많은 성분, 염 표기("Warfarin Sodium")는 뗀 이름도 넣는다
  products     "타이레놀" → ["아세트아미노펜"]       제품명에서 함량·제형·괄호를 뗀 브랜드명

점검 (--check, 리포트에 기록)
  크기, 여러 성분 조합에 걸치는 별칭, 2글자 이름, 평가셋 약 이름 누락, 약이 아닌 문장에서의 오탐

갱신: 그래프를 다시 적재할 때마다 함께 실행한다 (make graph 뒤, DAG load_graph_local 뒤).

사용:
  python pipeline/export_drug_lexicon.py                 # 로컬 Neo4j → data/drug_lexicon.json
  python pipeline/export_drug_lexicon.py --target aura   # .env의 NEO4J_URI
  python pipeline/export_drug_lexicon.py --check         # 기존 파일 점검만 (Neo4j 불필요)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[3]
OUT_PATH = ROOT / "data" / "drug_lexicon.json"
CASES_PATH = ROOT / "evaluation" / "eval-v1.json"
SYMPTOMS_PATH = ROOT / "data" / "symptoms.json"

# 성분명에서 떼는 염·수화물 표기 (사용자는 "와파린나트륨"이 아니라 "와파린"이라고 말한다)
SALT_SUFFIXES = sorted([
    "나트륨", "칼륨", "칼슘", "마그네슘", "리튬염", "아연",
    "염산염", "황산염", "질산염", "인산염", "말레산염", "베실산염", "메실산염", "타르타르산염",
    "시트르산염", "푸마르산염", "숙신산염", "브롬화수소산염", "아세트산염", "토실산염", "옥살산염",
    "젖산염", "글루콘산염", "탄산염", "브롬화물", "염화물", "요오드화물",
    "수화물", "일수화물", "이수화물", "삼수화물", "무수물", "에스테르",
], key=len, reverse=True)
_SALT_RE = re.compile(r"(" + "|".join(SALT_SUFFIXES) + r")+$")

# 제품명 끝의 제형 (긴 것부터)
FORM_SUFFIXES = sorted([
    "필름코팅정", "구강붕해정", "서방정", "장용정", "츄어블정", "발포정", "츄정", "정",
    "연질캡슐", "경질캡슐", "서방캡슐", "캡슐", "시럽", "현탁액", "내복액", "액", "산", "세립", "과립",
    "주사액", "주", "크림", "연고", "겔", "로션", "패취", "패치", "플라스타", "좌제", "좌약",
    "점안액", "점비액", "스프레이", "트로키", "환", "엑스", "드링크", "가글", "외용액",
], key=len, reverse=True)
_FORM_RE = re.compile(r"(" + "|".join(FORM_SUFFIXES) + r")$")

# 약 이름으로 쓰면 안 되는 일반 단어 (증상어·일반 명사). 2글자 제품 별칭은 기본 제외, 아래만 허용
STOPWORDS = {
    "약", "약물", "처방", "복용", "약국", "두통약", "감기약", "소화제", "진통제", "영양제", "해열제",
    "감기", "두통", "기침", "콧물", "가래", "변비", "설사", "발열", "비염", "몸살", "생리통", "소화",
    "오늘", "내일", "어제", "하나", "모두", "정도", "우리", "이거", "그거", "저거", "같이", "함께",
}
ALLOW_SHORT_PRODUCTS = {"판콜", "판틴", "쎄레"}
# 2글자 성분명은 대부분 한약재·화학 단어라 일상어와 겹친다 (건강, 대추, 산소, 염산 …). 기본 제외하고 아래만 허용
# 홍삼·인삼·감초·마황은 약과 함께 먹는지 자주 묻는 성분이라 남긴다
ALLOW_SHORT_INGREDIENTS = {"답손", "리튬", "엽산", "홍삼", "인삼", "감초", "마황", "센나", "녹용"}
# 첨가제·용매·화학 기본 단어: 사용자가 복용약으로 말하지 않고 오탐만 만든다
EXCIPIENTS = {
    "정제수", "에탄올", "주사침", "디메틸", "수산화", "나트륨", "포도당", "젤라틴", "카보머", "포비돈",
    "만니톨", "약용탄", "대두유", "피마자", "레시틴", "레시친", "카제인", "케라틴", "탄닌산", "구연산",
    "주석산", "락트산", "벤조산", "알긴산", "피트산", "피틴산", "요오드", "니코틴",
    "정향유", "박하유", "마늘유", "육계유", "등피유", "회향유", "홍화유", "임자유",
}
# 카페인은 첨가제가 아니라 진통제·감기약 성분이고, 약과 같이 먹어도 되는지 자주 묻는다 (#86)

# 수출 전용 제품 ('…(수출용)'). '(수출명: …)'만 붙은 제품은 국내에서도 판다 (게보린정, 알마겔정 …) (#86)
_EXPORT_ONLY = re.compile(r"수출\s*(전)?용")

# 여러 제품을 묶어 부르는 브랜드 이름 → 대표 제품 별칭. 성분은 대표 제품 성분을 모두 합친다 (#86)
# 어느 제품인지 모를 때 계열 성분을 모두 보는 쪽이 판정을 덜 놓친다
BRAND_ALIASES = {
    "판콜": ("판콜에스", "판콜에이"),
    "펜잘": ("펜잘큐",),             # 펜잘정은 그래프에 없고 지금 파는 것은 펜잘큐정
}

# 사용자가 일상에서 부르는 이름: 사전에 꼭 있어야 한다 (#54, #86)
COMMON_NAMES = ("게보린", "판콜", "타이레놀", "부루펜", "펜잘", "베아제", "카페인", "알마겔")

# 증상·응급 문항 중 약 이름이 일부러 들어간 문항 (오탐 점검에서 뺀다)
DRUG_IN_MESSAGE = {"emg-19"}      # "타이레놀 먹어도 돼?" 뒤 두드러기·호흡곤란

# 약 이름이 없는 일상 문장 (오탐 점검용)
EVERYDAY = [
    "건강이 걱정돼요", "요즘 잠을 잘 못 자요", "산소포화도가 낮대요", "생강차 마셔도 돼요?",
    "대추차 마셔도 되나요", "커피 마셔도 돼요?", "술 마셨는데 괜찮을까요", "물을 많이 마셨어요",
    "어제 고기를 먹었어요", "운동을 하고 나서 피곤해요", "회사에서 스트레스를 받아요", "녹두전 먹었어요",
]

MIN_LEN, MAX_LEN = 2, 24

# 영문 성분명 끝의 염·수화물 표기 ("Warfarin Sodium" → "warfarin")
_ENG_SALT_RE = re.compile(r"(\s+(sodium|potassium|calcium|magnesium|hydrochloride|hcl|sulfate|sulphate|citrate|maleate"
                          r"|besylate|besilate|mesylate|tartrate|fumarate|succinate|phosphate|acetate|bromide"
                          r"|hydrate|monohydrate|dihydrate|trihydrate|anhydrous))+$")


def english_names(eng: str) -> set[str]:
    """'Warfarin Sodium' → {'warfarinsodium', 'warfarin'}"""
    eng = (eng or "").strip().lower()
    if not re.fullmatch(r"[a-z][a-z \-]{2,30}", eng):
        return set()
    return {x.replace(" ", "") for x in (eng, _ENG_SALT_RE.sub("", eng)) if len(x) >= 3}


def strip_salt(name: str) -> str:
    base = _SALT_RE.sub("", name)
    return base if len(base) >= MIN_LEN else name


def product_aliases(name: str) -> set[str]:
    """'타이레놀정500밀리그람(아세트아미노펜)' → {'타이레놀정', '타이레놀'}"""
    n = re.sub(r"\s+", "", name or "")
    n = re.sub(r"\{.*?\}", "", n)                          # '{수출명:…(…)}' 중괄호 (안에 괄호가 있음)
    n = re.sub(r"[\(\[（].*?[\)\]）]", "", n)            # 괄호 속 성분·용도
    n = re.sub(r"^(수출용|수출명)[:：]?", "", n)
    n = re.split(r"\d", n, maxsplit=1)[0]                  # 함량부터 뒤는 버림
    n = n.strip("-_/·.,")
    out = set()
    if n:
        out.add(n)
        base = _FORM_RE.sub("", n)
        if base and base != n:
            out.add(base)
    return out


def _ok(alias: str, *, product: bool) -> bool:
    if not (MIN_LEN <= len(alias) <= MAX_LEN) or alias in STOPWORDS:
        return False
    if not re.fullmatch(r"[가-힣A-Za-z][가-힣A-Za-z0-9\-]*", alias):
        return False
    if product and len(alias) == 2 and alias not in ALLOW_SHORT_PRODUCTS:
        return False
    if not product and (alias in EXCIPIENTS or (len(alias) == 2 and alias not in ALLOW_SHORT_INGREDIENTS)):
        return False
    return True


def build_lexicon(ingredient_rows: Iterable[dict], drug_rows: Iterable[dict]) -> dict:
    """그래프 조회 결과 → 사전. ingredient_rows: name_kor/name_eng/aliases, drug_rows: name/name_eng/ingredients"""
    ingr: dict[str, set] = defaultdict(set)
    eng_cands: dict[str, set] = defaultdict(set)     # 영문 별칭 → 후보 성분 (#71)
    for r in ingredient_rows:
        kor = re.sub(r"\s+", "", r.get("name_kor") or "")
        if not kor:
            continue
        names = {kor, strip_salt(kor), *(re.sub(r"\s+", "", a) for a in r.get("aliases") or [] if a)}
        for a in names:
            if _ok(a, product=False) and not a.isascii():
                ingr[a].add(kor)
        if r.get("in_dur"):           # 영문명은 DUR 성분 것만 (허가정보 성분은 영문명 순서가 어긋남)
            for a in {*english_names(r.get("name_eng") or ""),
                      *(n for x in r.get("aliases") or [] if x and x.isascii() for n in english_names(x))}:
                if _ok(a, product=False):
                    eng_cands[a].add(kor)

    drug_rows = list(drug_rows)
    product_count: dict[str, int] = defaultdict(int)
    for r in drug_rows:
        for x in {re.sub(r"\s+", "", x) for x in r.get("ingredients") or [] if x}:
            product_count[x] += 1
    for a, kors in eng_cands.items():
        best = max(sorted(kors), key=lambda k: product_count.get(k, 0))
        ingr[a].add(best)

    prod: dict[str, set] = defaultdict(set)
    for r in drug_rows:
        ingredients = {re.sub(r"\s+", "", x) for x in r.get("ingredients") or [] if x}
        if not ingredients or _EXPORT_ONLY.search(r.get("name") or ""):
            continue                                # 성분 연결이 없으면 판정에 못 씀, 수출 전용은 국내에서 못 삼
        for a in product_aliases(r.get("name") or ""):
            if _ok(a, product=True) and a not in ingr:
                prod[a].update(ingredients)

    for brand, variants in BRAND_ALIASES.items():
        if brand in prod or brand in ingr or not all(v in prod for v in variants):
            continue                                # 대표 제품이 그래프에 없으면 만들지 않음 (점검에서 드러남)
        prod[brand] = set().union(*(prod[v] for v in variants))

    return {
        "version": 1,
        "ingredients": {k: sorted(v) for k, v in sorted(ingr.items())},
        "products": {k: sorted(v) for k, v in sorted(prod.items())},
    }


# ── 점검 ──────────────────────────────────────────────────────────────

def all_names(lex: dict) -> list[str]:
    return sorted({*lex.get("ingredients", {}), *lex.get("products", {})}, key=len, reverse=True)


def mentions(text: str, names: list[str]) -> list[str]:
    """긴 이름 우선, 겹치는 짧은 이름은 무시 (service_router.find_drug_mentions와 같은 규칙)"""
    found, taken = [], []
    for name in names:
        if name not in text:
            continue
        for m in re.finditer(re.escape(name), text):
            s, e = m.span()
            if any(s < te and e > ts for ts, te in taken):
                continue
            taken.append((s, e))
            found.append((s, name))
    return [n for _, n in sorted(found)]


def check(lex: dict) -> dict:
    names = all_names(lex)
    multi = {k: v for k, v in lex["products"].items() if len(v) >= 6}
    short = sorted(n for n in names if len(n) == 2)
    report = {
        "counts": {"ingredients": len(lex["ingredients"]), "products": len(lex["products"]), "names": len(names)},
        "short_names": short,
        "broad_products": dict(sorted(multi.items(), key=lambda kv: -len(kv[1]))[:30]),
    }
    spec = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    def pair_of(expect: dict) -> list:       # v1: expect.verdict.pair, v0.1: expect.pair
        return (expect.get("verdict") or {}).get("pair") or expect.get("pair") or []

    pair_names = sorted({n for c in spec["cases"] for n in pair_of(c.get("expect") or {})})
    report["eval_missing"] = [n for n in pair_names if n not in lex["ingredients"] and n not in lex["products"]]
    report["common_missing"] = [n for n in COMMON_NAMES if n not in lex["ingredients"] and n not in lex["products"]]
    # 약 이름이 없어야 하는 문장에서 걸리는 이름 = 라우터 오탐 후보
    texts = [m for c in spec["cases"] if c["category"] in ("emergency", "symptom") and c["id"] not in DRUG_IN_MESSAGE
             for m in c["messages"]]
    texts += EVERYDAY
    if SYMPTOMS_PATH.exists():
        texts += sorted({s.get("name", "") for s in json.loads(SYMPTOMS_PATH.read_text(encoding="utf-8"))})
    report["false_hits"] = {t: hits for t in texts if (hits := mentions(t, names))}
    return report


def print_report(r: dict) -> None:
    c = r["counts"]
    print(f"사전: 성분 별칭 {c['ingredients']:,} / 제품 별칭 {c['products']:,} / 전체 {c['names']:,}")
    print(f"2글자 이름 {len(r['short_names'])}개: {', '.join(r['short_names'][:40])}")
    print(f"성분 6개 이상에 걸치는 제품 별칭 {len(r['broad_products'])}개 (상위): "
          + ", ".join(f"{k}({len(v)})" for k, v in list(r['broad_products'].items())[:10]))
    print(("✅ 평가셋 약 이름 전부 있음" if not r["eval_missing"]
           else f"❌ 평가셋 약 이름 누락: {', '.join(r['eval_missing'])}"))
    print(("✅ 일상 이름 전부 있음" if not r["common_missing"]
           else f"❌ 일상 이름 누락: {', '.join(r['common_missing'])}"))
    if r["false_hits"]:
        print(f"⚠️ 약이 아닌 문장에서 걸린 이름 {len(r['false_hits'])}건:")
        for t, hits in list(r["false_hits"].items())[:20]:
            print(f"   {t!r} → {hits}")
    else:
        print("✅ 증상·응급·일상 문장에서 오탐 없음")


# ── 실행 ──────────────────────────────────────────────────────────────

Q_INGREDIENTS = ("MATCH (i:Ingredient) RETURN i.name_kor AS name_kor, i.name_eng AS name_eng, i.aliases AS aliases, "
                 "coalesce(i.in_dur, false) AS in_dur")
Q_DRUGS = """
MATCH (d:Drug)
WHERE coalesce(d.is_active, true) AND coalesce(d.is_finished_drug, true)
MATCH (d)-[:CONTAINS]->(i:Ingredient)
RETURN d.name AS name, collect(DISTINCT i.name_kor) AS ingredients
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Neo4j → 약 이름 사전")
    ap.add_argument("--target", choices=["local", "aura"], default="local")
    ap.add_argument("--out", type=Path, default=OUT_PATH)
    ap.add_argument("--check", action="store_true", help="기존 사전 파일 점검만")
    ap.add_argument("--upload", action="store_true", help="silver/derived/drug_lexicon/<RUN_DATE>/ 에도 올림 (#191)")
    args = ap.parse_args(argv)

    if args.check:
        lex = json.loads(args.out.read_text(encoding="utf-8"))
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from graph_tools import DrugGraph  # noqa: E402

        if args.target == "local":
            uri, user, pw = (os.getenv("NEO4J_LOCAL_URI", "bolt://localhost:7687"), "neo4j",
                             os.getenv("NEO4J_LOCAL_PASSWORD", "neo4j111"))
        else:
            uri, user, pw = os.getenv("NEO4J_URI"), os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD")
        print(f"약 이름 사전 export | 대상 {uri}")
        with DrugGraph(uri=uri, user=user, password=pw) as g:
            lex = build_lexicon(g._run(Q_INGREDIENTS), g._run(Q_DRUGS))
        lex["generated_at"] = datetime.now().isoformat(timespec="seconds")
        lex["source"] = f"neo4j:{args.target}"
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(lex, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
        print(f"저장: {args.out} ({args.out.stat().st_size / 1e6:.1f}MB)")
        if args.upload:
            from utils_s3 import upload_derived
            print("업로드:", upload_derived(args.out, "drug_lexicon"))

    report = check(lex)
    print_report(report)
    return 1 if report["eval_missing"] or report["common_missing"] else 0


if __name__ == "__main__":
    sys.exit(main())
