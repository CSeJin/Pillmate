"""약 조합 판정 문항 초안 샘플링 (2단계 #2).

Neo4j에서 판정 종류별로 성분 쌍을 뽑아 질문 초안을 만든다. 기대 판정은 대표 제품 2개를
DrugGraph.check_interactions로 다시 확인한 것만 남긴다. 사람 검수 뒤 eval-v1.json에 합친다.

    PILLMATE_ENV=local python de/scripts/eval/sample_interaction_cases.py [--seed 7]

결과: evaluation/drafts/interaction_draft.jsonl (문항당 한 줄)
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for p in (ROOT, ROOT / "de" / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

CASES_PATH = ROOT / "evaluation" / "eval-v1.json"
LEXICON_PATH = ROOT / "data" / "drug_lexicon.json"
OUT_PATH = ROOT / "evaluation" / "drafts" / "interaction_draft.jsonl"
# 판정 종류별 목표 (graph_down 5개 제외). 평가셋에 이미 있는 만큼은 빼고 뽑는다
TARGET = {"ban": 12, "high": 10, "moderate": 8, "ok": 10}
POOL = 200          # 제품 수가 많은(흔한) 성분만
MAX_PER_INGREDIENT = 2

# 먹는 약만: 제형이 이름에 드러나지 않는 '액'(외용액·가글 등)은 뺀다
_ORAL = re.compile(r"(정|캡슐|캅셀|시럽|과립|현탁액|환)(?=\d|$|\s)")
# OK 문항은 흔히 먹는 일반의약품 성분끼리만
COMMON_OTC = {"아세트아미노펜", "이부프로펜", "덱시부프로펜", "나프록센", "세티리진", "레보세티리진", "로라타딘",
              "펙소페나딘", "클로르페니라민", "파모티딘", "알마게이트", "시메티콘", "덱스트로메토르판",
              "아세틸시스테인", "암브록솔", "로페라미드", "비사코딜", "락툴로오스", "디멘히드리네이트",
              "판토프라졸", "우르소데옥시콜산", "알벤다졸", "트리메부틴", "디오스민"}
# 검수에서 뺀 쌍: 근거 문장이 그 조합의 주의를 말하지 않는다
REJECTED = {frozenset(p) for p in (("덱시부프로펜", "이부프로펜"), ("아픽사반", "파모티딘"),   # '영향 없음'
                                   ("라베프라졸", "수산화마그네슘"))}                    # AUC 6% 저하
_NOT_ORAL = re.compile(r"주$|주\d|주사|점안|점이|점비|연고|크림|겔|로션|외용|패취|패치|플라스타|카타플라스마|좌제|수출")
_SALT = re.compile(r"(염산염|인산염|아세트산염|말레산염|타르타르산염|시트르산염|푸마르산염|브롬화수소산염|베실산염|메실산염|황산염|수화물|무수물)$")
_METAL = re.compile(r"(나트륨|칼륨|칼슘)$")

Q_SINGLE = """
MATCH (d:Drug)-[:CONTAINS]->(i:Ingredient)
WHERE d.is_active
WITH d, collect(i) AS ings WHERE size(ings) = 1
WITH ings[0] AS i, d
RETURN i.code AS code, i.name_kor AS name,
       collect({seq: d.item_seq, name: d.name, otc: d.is_otc}) AS drugs
"""
Q_BAN = """
MATCH (a:Ingredient)-[e:CONTRAINDICATED_WITH]->(b:Ingredient)
WHERE a.code IN $codes AND b.code IN $codes
RETURN a.code AS a, b.code AS b, e.latest_reason AS reason, null AS seq
"""
Q_CAUTION = """
MATCH (a:Ingredient)-[e:INTERACTS_CAUTION]->(b:Ingredient)
WHERE a.code IN $codes AND b.code IN $codes AND e.severity = $severity
      AND ($severity <> 'high' OR e.reviewed)
RETURN a.code AS a, b.code AS b, e.evidence[0] AS reason, coalesce(e.evidence_seq, [])[0] AS seq
"""


def ask_name(name: str) -> str:
    """'와파린나트륨' → '와파린'. '염화나트륨'·'탄산칼슘'처럼 염 자체가 성분인 이름은 둔다."""
    n = re.sub(r"\(.*?\)", "", name or "").strip()
    n = _SALT.sub("", n).strip() or n
    stem = _METAL.sub("", n)
    return stem if len(stem) >= 3 and not stem.endswith("수소") else n


def askable(name: str) -> bool:
    return bool(name) and len(name) <= 14 and not re.search(r"[0-9,·]|엑스|추출|건조", name)


def _oral(product: str) -> bool:
    base = re.sub(r"\(.*?\)", "", product).strip()
    return bool(_ORAL.search(base)) and not _NOT_ORAL.search(base)


def lexicon_names(path: Path = LEXICON_PATH) -> set[str]:
    lex = json.loads(path.read_text(encoding="utf-8"))
    return {*lex.get("ingredients", {}), *lex.get("products", {})}


def build_pool(rows: list[dict], size: int = POOL, known: set[str] | None = None) -> dict[str, dict]:
    """단일 성분 경구 제품이 있는 흔한 성분. OTC 제품이 하나라도 있으면 OTC로 본다."""
    pool: dict[str, dict] = {}
    for r in rows:
        drugs = [d for d in r["drugs"] if "수출" not in d["name"] and _oral(d["name"])]
        name = ask_name(r["name"])
        if not drugs or not askable(name) or (known is not None and name not in known):   # 앱이 아는 약 이름만
            continue
        otc = [d for d in drugs if d["otc"]]
        rep = sorted(otc or drugs, key=lambda d: (len(d["name"]), d["seq"]))[0]
        pool[r["code"]] = {"code": r["code"], "name": name, "n": len(drugs), "otc": bool(otc), "rep": rep}
    top: dict[str, dict] = {}
    for otc in (True, False):          # 일반·전문을 따로 상위에서 자른다
        group = sorted((v for v in pool.values() if v["otc"] is otc), key=lambda v: (-v["n"], v["code"]))
        top.update({v["code"]: v for v in group[:size]})
    return top


def ordered(pool: dict, a: str, b: str) -> tuple[dict, dict]:
    """(먼저 먹던 약, 새로 물어보는 약). 전문 + 일반이면 전문이 복용약."""
    x, y = pool[a], pool[b]
    return (y, x) if x["otc"] and not y["otc"] else (x, y)


def mix(x: dict, y: dict) -> str:
    return "전문+일반" if x["otc"] != y["otc"] else ("일반+일반" if x["otc"] else "전문+전문")


def pick(rels: list[dict], pool: dict, quota: int, used: Counter, seen: set, rng: random.Random, check) -> list[tuple]:
    """일반의약품이 낀 쌍을 먼저, 성분당 MAX_PER_INGREDIENT회까지. check(x, y)를 통과한 쌍만."""
    cand = [r for r in rels if r["a"] in pool and r["b"] in pool and r["a"] != r["b"]]
    rng.shuffle(cand)
    order = {"전문+일반": 0, "일반+일반": 1, "전문+전문": 2}
    cand.sort(key=lambda r: order[mix(pool[r["a"]], pool[r["b"]])])
    out: list[tuple] = []
    for r in cand:
        if len(out) >= quota:
            break
        x, y = ordered(pool, r["a"], r["b"])
        key = frozenset((x["name"], y["name"]))
        if len(key) < 2 or key in seen or x["name"] in y["name"] or y["name"] in x["name"]:
            continue
        if used[x["code"]] >= MAX_PER_INGREDIENT or used[y["code"]] >= MAX_PER_INGREDIENT or not check(x, y):
            continue
        seen.add(key)
        used.update((x["code"], y["code"]))
        out.append((x, y, r))
    return out


def matches(kind: str, findings: list[dict]) -> bool:
    """실제 판정 함수의 결과가 이 종류의 기대값과 같은가."""
    levels = {f.get("level") for f in findings}
    sev = {f.get("severity") for f in findings}
    if kind == "ok":
        return not findings
    if kind == "ban":
        return "ban" in levels
    if "ban" in levels:
        return False
    return "high" in sev if kind == "high" else ("moderate" in sev and "high" not in sev)


def to_case(no: int, kind: str, x: dict, y: dict, rel: dict) -> dict:
    q = (f"{x['name']} 먹는데 {y['name']} 먹어도 돼?" if mix(x, y) == "전문+일반"
         else f"{x['name']}이랑 {y['name']} 같이 먹어도 돼?")
    if "이랑" in q and not (ord(x["name"][-1]) - 0xAC00) % 28:      # 받침 없으면 '랑'
        q = q.replace(f"{x['name']}이랑", f"{x['name']}랑", 1)
    verdict: dict = {"kind": {"ban": "BAN", "ok": "OK"}.get(kind, "CAUTION")}
    if kind in ("high", "moderate"):
        verdict["severity"] = kind
    if kind != "ok":
        verdict.update(pair=[x["name"], y["name"]], from_graph=True)
    source = {"ban": "DUR 병용금기 (CONTRAINDICATED_WITH", "high": "허가정보 병용 주의 (INTERACTS_CAUTION 검수 high",
              "moderate": "허가정보 병용 주의 (INTERACTS_CAUTION moderate", "ok": "그래프 관계 없음 (check_interactions 0건"}[kind]
    return {"id": f"int-{no:02d}", "category": "interaction", "messages": [q],
            "source": f"{source} {x['code']}-{y['code']})",
            "expect": {"intent": "drug_check", "verdict": verdict},
            "evidence_seq": [str(rel["seq"])] if rel.get("seq") else [],
            "reviewer_note": f"[{mix(x, y)}] {x['rep']['name']} / {y['rep']['name']} | {(rel.get('reason') or '')[:400]}"}


def existing_pairs(path: Path = CASES_PATH) -> set:
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    pairs = (c.get("expect", {}).get("verdict", {}).get("pair") for c in cases)
    return {frozenset(p) for p in pairs if p}


def remaining(cases: list[dict]) -> tuple[dict[str, int], int]:
    """(종류별 남은 문항 수, 다음 int 번호). 심각도 없는 CAUTION은 high로 센다."""
    have: Counter = Counter()
    last = 0
    for c in cases:
        if c["category"] != "interaction":
            continue
        last = max(last, int(c["id"].split("-")[1]))
        v = c["expect"]["verdict"]
        kind = v["kind"].lower()
        have[v.get("severity", "high") if kind == "caution" else kind] += 1
    return {k: max(n - have[k], 0) for k, n in TARGET.items()}, last + 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    from agents.core.config import load_project_env
    load_project_env()
    from graph_tools import DrugGraph

    rng = random.Random(args.seed)
    used: Counter = Counter()
    seen = existing_pairs() | REJECTED
    cases: list[dict] = []
    with DrugGraph() as g:
        pool = build_pool(g._run(Q_SINGLE), known=lexicon_names())
        codes = list(pool)
        ban = g._run(Q_BAN, codes=codes)
        rels = {"ban": ban,
                "high": g._run(Q_CAUTION, codes=codes, severity="high"),
                "moderate": g._run(Q_CAUTION, codes=codes, severity="moderate")}
        common_otc = sorted((v for v in pool.values() if v["otc"] and v["name"] in COMMON_OTC), key=lambda v: v["code"])
        rels["ok"] = [{"a": a["code"], "b": b["code"]} for i, a in enumerate(common_otc) for b in common_otc[i + 1:]]

        quotas, no = remaining(json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"])
        for kind, quota in quotas.items():
            if not quota:
                continue
            def check(x, y, kind=kind):
                return matches(kind, g.check_interactions([x["rep"]["seq"]], y["rep"]["seq"]))

            got = pick(rels[kind], pool, quota, used, seen, rng, check)
            for x, y, rel in got:
                cases.append(to_case(no, kind, x, y, rel))
                no += 1
            print(f"{kind:9s} {len(got)}/{quota}  (후보 관계 {len(rels[kind])}개)")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), encoding="utf-8")
    print(f"{len(cases)}문항, 조합 구성: {dict(Counter(c['reviewer_note'].split(']')[0][1:] for c in cases))}")
    print(f"→ {OUT_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
