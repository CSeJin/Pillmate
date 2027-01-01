"""
[GRAPH 1] Silver → Neo4j Knowledge Graph 적재

입력 (각 prefix의 최신 날짜 폴더만 사용)
  silver/dur_ingredient/{type}/        DUR 성분정보 (금기·주의 엣지의 기준 데이터)
  silver/dur_ingredient/code_map/      원료코드(M/I) → DUR 성분코드(D) 공식 매핑
  silver/drugs/drug_permit/            제품 마스터 (허가정보)
  silver/drug_ingredients/             제품-주성분 (허가정보, M코드)
  silver/dur_interactions/{임부·연령·노인}/  DUR 품목정보 (제품 단위 지정)

그래프 스키마
  (:Drug {item_seq})-[:CONTAINS]->(:Ingredient {code})
  (:Ingredient)-[:CONTRAINDICATED_WITH]-(:Ingredient)        성분 쌍당 엣지 1개, code 사전순 lo→hi로 저장 (조회 시 방향 무시)
  (:Ingredient)-[:RESTRICTED_FOR]->(:PatientGroup {code})     PREGNANT / PEDIATRIC / ELDERLY
  (:Ingredient)-[:BELONGS_TO]->(:EffectGroup {name})          효능군중복 검사용
  (:Drug)-[:DUR_FLAGGED {ingr_codes}]->(:PatientGroup)        DUR 품목정보가 이 '제품'을 임부·연령·노인 대상으로 지정
                                                               (서방정 등 특정 제형에만 해당하는 성분 금기의 제품별 판정 근거)
  Ingredient 속성: dose_limits(1일 최대투여량), term_limits(최대투여기간)

Ingredient.code 규칙
  DUR 성분코드가 있으면 D코드 (예: D000762)
  DUR에 없는 성분은 'M:' + 원료코드 (금기 대상은 아니지만 동일 성분 중복 검사에 필요)

사용법
  python load_graph.py            # 증분 적재 (MERGE)
  python load_graph.py --reset    # 그래프 전체 삭제 후 재적재
"""
import argparse
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger

# override=False: 셸의 RUN_DATE 등과 먼저 읽은 config/.env.local이 우선 (override=True면 .env의 빈 RUN_DATE=가 덮어 오늘 날짜 폴더로 올라감, #189)
load_dotenv(Path(__file__).resolve().parents[2] / "config" / ".env", override=False)
from utils_s3 import list_keys, download_json
import label_age  # noqa: E402  (#160 허가정보 제품별 연령 금기)

from neo4j import GraphDatabase

BATCH = 2000
DATE_RE = re.compile(r"/(\d{4}-\d{2}-\d{2})/")

DUR_SOURCE = "식약처 DUR 성분정보"
DUR_SOURCE_URL = "https://www.data.go.kr/data/15056780/openapi.do"

PATIENT_GROUPS = [
    {"code": "PREGNANT",  "name": "임부"},
    {"code": "PEDIATRIC", "name": "소아·청소년"},
    {"code": "ELDERLY",   "name": "노인(65세 이상)"},
]
TYPE_TO_GROUP = {
    "pregnancy_ban": "PREGNANT",
    "age_specific_ban": "PEDIATRIC",
    "elderly_caution": "ELDERLY",
}


# ─────────────────────────────────────
# S3 로드
# ─────────────────────────────────────
LABEL_PREFIX = "silver/label_interactions/"
LABEL_SOURCE = "식약처 의약품 제품 허가정보 사용상의 주의사항"
LABEL_SOURCE_URL = "https://www.data.go.kr/data/15095677/openapi.do"


CLASS_PREFIX = "C:"            # etl_label_interaction.CLASS_PREFIX: 상대가 약효 계열인 행 (#142)


def confidence(support: int, reviewed: bool, is_class: bool = False) -> str:
    """간선 신뢰도 (#144, docs/label_precision.md 구간별 정밀도). 검수 O → reviewed,
    직접 관계 지지 10 이상(정밀도 90%) high · 3–9(75%) medium · 0–2(50–60%) low, 계열 간선(75%) medium"""
    if reviewed:
        return "reviewed"
    if is_class:
        return "medium"
    return "high" if support >= 10 else "medium" if support >= 3 else "low"


def label_docs() -> list[dict]:
    """silver/label_interactions 최신 날짜(또는 RUN_DATE)의 _manifest.json에 적힌 batch만 읽음
    (중간에 끊긴 업로드·이전 실행의 남은 파일 제외). 성분 쌍·계열 행에 같은 결과를 넘겨 한 번만 읽음"""
    manifests = [k for k in list_keys(LABEL_PREFIX) if k.endswith("/_manifest.json")]
    if not manifests:
        logger.warning(f"  {LABEL_PREFIX}: _manifest.json 없음 → INTERACTS_CAUTION 건너뜀 "
                       f"(etl_label_interaction.py --upload 를 끝까지 실행했는지 확인)")
        return []
    by_date = {m.group(1): k for k in manifests if (m := DATE_RE.search(k[len(LABEL_PREFIX) - 1:]))}
    rd = os.getenv("RUN_DATE")
    date = rd if rd in by_date else sorted(by_date)[-1]
    manifest = download_json(by_date[date]) or {}
    folder = by_date[date].rsplit("/", 1)[0]
    docs = []
    for name in manifest.get("batches", []):
        docs.extend((download_json(f"{folder}/{name}") or {}).get("items", []))
    if len(docs) != manifest.get("count", len(docs)):
        logger.warning(f"  label_interactions 건수 불일치: manifest {manifest.get('count')} / 읽음 {len(docs)}")
    logger.info(f"  {LABEL_PREFIX} ({date}, {manifest.get('rule_version')}): {len(docs):,}건")
    return docs


def label_caution_rows(docs: list[dict] | None = None) -> list[dict]:
    """silver/label_interactions (etl_label_interaction.py --upload 결과) → INTERACTS_CAUTION 간선 행
    - 방향(이부프로펜 문서 기준 / 와파린 문서 기준)과 관계(caution/contra)를 성분 쌍 하나로 합침
    - DUR 병용금기 간선이 이미 있는 쌍은 적재 쿼리에서 제외 (DUR이 우선)
    - 상대가 계열(C:…)인 행은 label_class_rows로 (INTERACTS_CAUTION_CLASS)"""
    docs = label_docs() if docs is None else docs
    sev_rank = {"moderate": 1, "high": 2}
    pairs: dict[tuple, dict] = {}
    for d in docs:
        m = d.get("metadata", {})
        a, b = m.get("subject_code"), m.get("partner_code")
        if not a or not b or a == b or m.get("candidate") is False:
            continue
        if a.startswith(CLASS_PREFIX) or b.startswith(CLASS_PREFIX):
            continue
        lo, hi = sorted([a, b])
        e = pairs.setdefault((lo, hi), {"lo": lo, "hi": hi, "relations": set(), "severity": "moderate",
                                        "support": 0, "reviewed": False, "effects": [], "evidence": [],
                                        "evidence_from": [], "evidence_seq": [], "item_seqs": [], "rule_version": m.get("rule_version")})
        e["relations"].add(m.get("relation") or "caution")
        if sev_rank.get(m.get("severity"), 0) > sev_rank[e["severity"]]:
            e["severity"] = m["severity"]
        named = int(str(m.get("combo_named") or "0").split("/")[0] or 0)    # 단일제 근거가 없으면 복합제 근거 수
        e["support"] = max(e["support"], int(m.get("support") or 0) or named)
        e["reviewed"] = e["reviewed"] or m.get("reviewed") == "O"
        for x in (m.get("effects") or "").split(", "):
            if x and x not in e["effects"]:
                e["effects"].append(x)
        if m.get("evidence"):
            # 두 방향(이부프로펜 문서 / 와파린 문서)의 근거 후보. 끝에서 근거 순위(evidence_rank, #139)로 2개 고름
            e.setdefault("_ev", []).append((-int(m.get("evidence_rank") or 0), len(e.get("_ev", [])), m["evidence"],
                                            m.get("subject") or a,                 # 어느 성분의 허가 문서 문장인지
                                            str(m.get("evidence_seq") or "")))     # 그 문장이 나온 제품 (출처 표시용)
        for seq in m.get("item_seqs") or []:
            if seq not in e["item_seqs"] and len(e["item_seqs"]) < 20:
                e["item_seqs"].append(seq)
    for e in pairs.values():
        # 순위가 같으면 읽은 순서(지지 수 많은 행이 앞) 그대로. 순위 없는 옛 silver는 앞의 2개
        for _, _, ev, src, seq in sorted(e.pop("_ev", []))[:2]:
            e["evidence"].append(ev)
            e["evidence_from"].append(src)
            e["evidence_seq"].append(seq)
    rows = [{**e, "relations": sorted(e["relations"]), "effects": e["effects"][:6],
             "confidence": confidence(e["support"], e["reviewed"])} for e in pairs.values()]
    by_conf = {c: sum(r["confidence"] == c for r in rows) for c in ("reviewed", "high", "medium", "low")}
    logger.info(f"  INTERACTS_CAUTION 후보 성분 쌍 {len(rows):,}개 (검수 O {sum(r['reviewed'] for r in rows):,}개, 신뢰도 {by_conf})")
    return rows


def label_class_rows(docs: list[dict] | None = None) -> list[dict]:
    """계열 행 → (성분)-[:INTERACTS_CAUTION_CLASS]->(계열) 간선. 방향은 '그 성분의 허가 문서가 그 계열을 적음'.
    관계(caution/contra/consult)는 합치고, 근거는 근거 순위(evidence_rank) 높은 2개"""
    sev_rank = {"moderate": 1, "high": 2}
    edges: dict[tuple, dict] = {}
    for d in (label_docs() if docs is None else docs):
        m = d.get("metadata", {})
        a, b = m.get("subject_code"), m.get("partner_code") or ""
        if not a or not b.startswith(CLASS_PREFIX) or m.get("candidate") is False:
            continue
        e = edges.setdefault((a, b), {"code": a, "cls": b[len(CLASS_PREFIX):], "relations": set(), "severity": "moderate",
                                      "support": 0, "reviewed": False, "effects": [], "evidence": [], "evidence_seq": [],
                                      "exclude": set(), "item_seqs": [], "rule_version": m.get("rule_version"), "_ev": []})
        e["relations"].add(m.get("relation") or "caution")
        if sev_rank.get(m.get("severity"), 0) > sev_rank[e["severity"]]:
            e["severity"] = m["severity"]
        named = int(str(m.get("combo_named") or "0").split("/")[0] or 0)
        e["support"] = max(e["support"], int(m.get("support") or 0) or named)
        e["reviewed"] = e["reviewed"] or m.get("reviewed") == "O"
        e["exclude"] |= set(m.get("exclude_codes") or [])
        for x in (m.get("effects") or "").split(", "):
            if x and x not in e["effects"]:
                e["effects"].append(x)
        if m.get("evidence"):
            e["_ev"].append((-int(m.get("evidence_rank") or 0), len(e["_ev"]), m["evidence"], str(m.get("evidence_seq") or "")))
        for seq in m.get("item_seqs") or []:
            if seq not in e["item_seqs"] and len(e["item_seqs"]) < 20:
                e["item_seqs"].append(seq)
    rows = []
    for e in edges.values():
        for _, _, ev, seq in sorted(e.pop("_ev"))[:2]:
            e["evidence"].append(ev)
            e["evidence_seq"].append(seq)
        rows.append({**e, "relations": sorted(e["relations"]), "exclude": sorted(e["exclude"]), "effects": e["effects"][:6],
                     "confidence": confidence(e["support"], e["reviewed"], is_class=True)})
    logger.info(f"  INTERACTS_CAUTION_CLASS 후보 {len(rows):,}개 (성분 {len({r['code'] for r in rows}):,}종 → "
                f"계열 {len({r['cls'] for r in rows}):,}개, consult만 {sum(r['relations'] == ['consult'] for r in rows):,}개)")
    return rows


def drug_class_rows() -> tuple[list[dict], list[dict]]:
    """silver/drug_classes (etl_label_interaction.py --upload가 data/drug_classes.json을 올림) → 계열 노드, MEMBER_OF 행"""
    classes = latest_items("silver/drug_classes/")
    nodes = [{"name": c["name"], "aliases": c.get("aliases", []), "atc": c.get("atc", []), "exclude_atc": c.get("exclude", []),
              "basis": c.get("basis", ""), "n_members": len(c.get("members", [])),
              "judge": c.get("judge", True)} for c in classes]
    members = [{"code": m["code"], "cls": c["name"], "atc": m.get("atc", ""), "by": m.get("by", "atc")}
               for c in classes for m in c.get("members", [])]
    logger.info(f"  DrugClass {len(nodes):,}개, MEMBER_OF {len(members):,}개")
    return nodes, members


def latest_items(prefix: str) -> list[dict]:
    """prefix 아래 날짜 폴더 중 가장 최신 것만 읽기 (ETL 재실행으로 날짜 폴더가 여러 개여도 안전)"""
    keys = [k for k in list_keys(prefix) if k.endswith(".json")]
    dates = sorted({m.group(1) for k in keys if (m := DATE_RE.search(k[len(prefix) - 1:]))})
    if not dates:
        logger.warning(f"  {prefix}: 데이터 없음")
        return []
    rd = os.getenv("RUN_DATE")
    latest = rd if rd in dates else dates[-1]      # RUN_DATE 폴더가 있으면 그 날짜 (덤프와 같은 기준으로 맞춤)
    items = []
    for k in keys:
        if f"/{latest}/" in k:
            items.extend((download_json(k) or {}).get("items", []))
    logger.info(f"  {prefix} ({latest}): {len(items)}건")
    return items


def meta(x: dict) -> dict:
    return x.get("metadata", x)


# 공식 코드 매핑(code_map)에 없는 원료를 이름으로 DUR 성분에 연결할 때 쓰는 정규화
# 예) '아세트아미노펜 제피세립' / '아세트아미노펜(미분화)' / '판토텐산 칼슘' → DUR 성분명과 비교
FORM_WORDS = ["코팅과립", "제피세립", "직타용", "미분화", "미립자", "과립", "세립", "분말", "결정"]
_FORM_RE = re.compile("|".join(sorted(FORM_WORDS, key=len, reverse=True)))
_HANGUL_RE = re.compile(r"[가-힣]")


# 염·수화물 표기 (원료명 → DUR 기준 성분명). 식약처가 DUR 성분을 염 없는 이름으로 합치면서(2026-12-31 수집: 로페라미드염산염
# D000222 → 로페라미드 D001496) code_map에서 빠진 원료가 생겨, 이름 연결이 실패할 때만 염을 떼고 다시 찾는다 (#189)
SALT_SUFFIXES = sorted([
    "염산염", "황산염", "질산염", "인산염", "초산염", "아세트산염", "말레산염", "메실산염", "베실산염", "토실산염",
    "타르타르산염", "시트르산염", "구연산염", "푸마르산염", "숙신산염", "브롬화수소산염", "브롬화물",
    "수화물", "무수물", "이수화물", "삼수화물", "일수화물",
], key=len, reverse=True)
SALT_PREFIXES = sorted(["염산", "황산", "질산", "인산", "초산", "말레인산", "구연산", "푸마르산", "숙신산", "타르타르산",
                        "메실산", "베실산", "브롬화수소산"], key=len, reverse=True)
SALT_MIN_BASE = 3


def salt_bases(name: str) -> list[str]:
    """'로페라미드염산염' → ['로페라미드'], '염산로페라미드' → ['로페라미드'], '…염산염일수화물' → 두 번까지 뗌.
    나트륨·칼륨처럼 성분 자체가 다른 DUR 성분일 수 있는 양이온 염은 떼지 않는다."""
    out, cur = [], name or ""
    for _ in range(2):
        nxt = next((cur[: -len(x)] for x in SALT_SUFFIXES if cur.endswith(x) and len(cur) - len(x) >= SALT_MIN_BASE),
                   None) or next((cur[len(x):] for x in SALT_PREFIXES
                                  if cur.startswith(x) and len(cur) - len(x) >= SALT_MIN_BASE), None)
        if not nxt:
            break
        out.append(nxt)
        cur = nxt
    return out


def canon_ingredient(name: str | None) -> str:
    """공백·괄호 속 원료 표기·원료 표기 단어 제거 (graph_tools.canon_ingredient와 같은 규칙)"""
    n = re.sub(r"\s+", "", name or "")
    n = re.sub(r"[\(\[]([^\)\]]*)[\)\]]", lambda m: "" if _FORM_RE.fullmatch(m.group(1)) else m.group(0), n)
    return _FORM_RE.sub("", n)


# ─────────────────────────────────────
# 그래프 데이터 구성
# ─────────────────────────────────────
class GraphData:
    def __init__(self):
        self.ingredients: dict[str, dict] = {}
        self.label_ages: dict[str, dict] = {}       # 제품별 허가정보 연령 금기 (#160)
        self.drugs: dict[str, dict] = {}
        self.contains: dict[tuple, dict] = {}
        self.pairs: dict[tuple, dict] = {}
        self.restrictions: dict[tuple, dict] = {}
        self.effects: dict[tuple, set] = defaultdict(set)
        self.dose_limits: dict[str, set] = defaultdict(set)
        self.term_limits: dict[str, set] = defaultdict(set)
        self.m2d: dict[str, set] = defaultdict(set)
        self.product_flags: dict[tuple, set] = defaultdict(set)   # (item_seq, group) → {성분코드}
        self.stats = defaultdict(int)
        self._name_index: dict[str, set] | None = None
        self._primary_index: dict[str, set] | None = None
        self.name_matched: dict[str, set] = {}       # 원료코드 → 이름으로 연결된 D코드 (검토용 로그)

    def name_index(self) -> dict[str, set]:
        """정규화한 한글 성분명 → DUR 성분코드 (DUR 성분명 + code_map의 원료명 별칭)"""
        if self._name_index is None:
            idx: dict[str, set] = defaultdict(set)
            for code, e in self.ingredients.items():
                if not e["in_dur"]:
                    continue
                for n in {e["name_kor"], *e["aliases"]}:
                    if n and _HANGUL_RE.search(n):          # 영문명은 순서 대응 오류가 있어 사용 안 함
                        idx[canon_ingredient(n)].add(code)
            idx.pop("", None)
            self._name_index = idx
        return self._name_index

    def primary_name_index(self) -> dict[str, set]:
        """DUR 성분의 대표 이름(name_kor)만 → 코드. 염을 뗀 이름은 별칭(code_map 원료명)에 붙이면
        '시트르산' → 시트르산칼륨처럼 다른 성분에 연결되므로 대표 이름과 같을 때만 쓴다 (#189)"""
        if self._primary_index is None:
            idx: dict[str, set] = defaultdict(set)
            for code, e in self.ingredients.items():
                if e["in_dur"] and e["name_kor"]:
                    idx[canon_ingredient(e["name_kor"])].add(code)
            idx.pop("", None)
            self._primary_index = idx
        return self._primary_index

    def add_ingredient(self, code: str, kor: str = "", eng: str = "", in_dur: bool = False):
        e = self.ingredients.setdefault(code, {"code": code, "name_kor": "", "name_eng": "",
                                               "aliases": set(), "in_dur": False})
        if kor and not e["name_kor"]:
            e["name_kor"] = kor
        if eng and not e["name_eng"]:
            e["name_eng"] = eng
        e["aliases"].update(x for x in (kor, eng) if x)
        e["in_dur"] = e["in_dur"] or in_dur

    # ── DUR 성분정보 ──────────────────────
    def build_dur(self, by_type: dict[str, list[dict]]):
        for row in by_type.get("combination_ban", []):
            m = meta(row)
            a, b = m.get("ingr_code_a"), m.get("ingr_code_b")
            if not (a and b):
                self.stats["병용금기_코드없음_스킵"] += 1
                continue
            self.add_ingredient(a, m.get("ingredient_a_kor", ""), m.get("ingredient_a_eng", ""), True)
            self.add_ingredient(b, m.get("ingredient_b_kor", ""), m.get("ingredient_b_eng", ""), True)
            lo, hi = sorted([a, b])
            e = self.pairs.setdefault((lo, hi), {"reasons": {}, "conditions": set(), "variants": set(),
                                                 "dates": set(), "n_records": 0})
            date = m.get("notification_date", "")
            if m.get("reason"):
                e["reasons"][m["reason"]] = max(e["reasons"].get(m["reason"], ""), date)
            if m.get("remark"):
                e["conditions"].add(m["remark"])          # 예: '48시간 이내 병용금기'
            if m.get("mix_ingr_a") or m.get("mix_ingr_b"):
                # 복합제 형태로도 금기가 적용된다는 근거 (A/B 방향은 원본 기준)
                e["variants"].add(json.dumps({
                    "a": a, "mix_a": m.get("mix_ingr_a", ""),
                    "b": b, "mix_b": m.get("mix_ingr_b", ""),
                }, ensure_ascii=False, sort_keys=True))
            if date:
                e["dates"].add(date)
            e["n_records"] += 1

        for t, group in TYPE_TO_GROUP.items():
            for row in by_type.get(t, []):
                m = meta(row)
                code = m.get("ingr_code_a")
                if not code:
                    continue
                self.add_ingredient(code, m.get("ingredient_a_kor", ""), m.get("ingredient_a_eng", ""), True)
                e = self.restrictions.setdefault((code, group), {
                    "level": "caution", "grades": set(), "ages": set(), "age_unknown": False,
                    "age_bases": set(), "reasons": set(), "remarks": set(), "forms": set(), "dur_type": t,
                })
                if m.get("level") == "ban":
                    e["level"] = "ban"
                if m.get("pregnancy_grade") is not None:
                    e["grades"].add(m["pregnancy_grade"])
                if t == "age_specific_ban":
                    if m.get("max_age_months") is None:
                        e["age_unknown"] = True
                    else:
                        e["ages"].add(m["max_age_months"])
                    if m.get("age_base"):
                        e["age_bases"].add(m["age_base"])
                for src, dst in (("reason", "reasons"), ("remark", "remarks"), ("form_name", "forms")):
                    if m.get(src):
                        e[dst].add(m[src])

        for row in by_type.get("effect_duplicate", []):
            m = meta(row)
            code, eff = m.get("ingr_code_a"), m.get("effect_name")
            if code and eff:
                self.add_ingredient(code, m.get("ingredient_a_kor", ""), m.get("ingredient_a_eng", ""), True)
                if m.get("sers_name"):
                    self.effects[(code, eff)].add(m["sers_name"])
                else:
                    self.effects[(code, eff)]

        for t, store, field in (("dose_caution", self.dose_limits, "max_qty"),
                                ("dosing_period_caution", self.term_limits, "max_term")):
            for row in by_type.get(t, []):
                m = meta(row)
                code = m.get("ingr_code_a")
                if code and m.get(field):
                    self.add_ingredient(code, m.get("ingredient_a_kor", ""), m.get("ingredient_a_eng", ""), True)
                    form = m.get("form_name") or "전체"
                    store[code].add(f"{form}: {m[field]}")

    # ── 코드 매핑 ─────────────────────────
    def build_code_map(self, rows: list[dict]):
        for r in rows:
            r = meta(r)
            if r.get("src_code") and r.get("dur_code"):
                self.m2d[r["src_code"]].add(r["dur_code"])
                self.add_ingredient(r["dur_code"], r.get("dur_name_kor", ""), r.get("dur_name_eng", ""), True)
                if r.get("src_name"):
                    self.ingredients[r["dur_code"]]["aliases"].add(r["src_name"])

    # ── 허가정보 (제품 + CONTAINS) ─────────
    def build_product_flags(self, by_type: dict[str, list[dict]]):
        """DUR 품목정보: 식약처가 성분 규칙을 실제 제품에 적용한 목록 (제형 조건 반영됨)"""
        for t, group in TYPE_TO_GROUP.items():
            for row in by_type.get(t, []):
                m = meta(row)
                seq, code = m.get("item_seq"), m.get("ingr_code_a")
                if seq and code:
                    self.product_flags[(seq, group)].add(code)
        self.stats["DUR_FLAGGED_제품지정"] = len(self.product_flags)

    def build_permit(self, products: list[dict], ingr_rows: list[dict]):
        for p in products:
            m = meta(p)
            seq = m.get("item_seq")
            if not seq:
                continue
            self.drugs[seq] = {
                "item_seq": seq,
                "name": m.get("name", ""),
                "name_eng": m.get("name_eng", ""),
                "manufacturer": m.get("manufacturer", ""),
                "etc_otc": m.get("etc_otc", ""),
                "is_otc": bool(m.get("is_otc")),
                "is_active": bool(m.get("is_active", True)),
                "is_finished_drug": bool(m.get("is_finished_drug", True)),
                "atc_code": m.get("atc_code", ""),
                "bar_codes": list(m.get("bar_codes") or []),
                "official_url": m.get("official_url", ""),
            }

        for r in ingr_rows:
            m = meta(r)
            seq, src = m.get("item_seq"), m.get("ingr_code", "")
            if not seq:
                continue
            if seq not in self.drugs:              # mcpn에만 있는 제품 → 최소 정보로 생성
                self.drugs[seq] = {"item_seq": seq, "name": m.get("item_name", ""), "etc_otc": m.get("etc_otc", ""),
                                   "is_otc": bool(m.get("is_otc")), "is_active": bool(m.get("is_active", True)),
                                   "is_finished_drug": True, "name_eng": "", "manufacturer": "",
                                   "atc_code": "", "bar_codes": [], "official_url": ""}
            d_codes = sorted(self.m2d.get(src, set()))
            mapped_by = "code_map" if d_codes else ""
            if not d_codes:      # 공식 매핑에 없으면 한글 성분명으로 DUR 성분 찾기 (그래도 없으면 염을 떼고, #189)
                name = canon_ingredient(m.get("ingr_name_kor", ""))
                d_codes = sorted(self.name_index().get(name, set()))
                mapped_by = "name" if d_codes else ""
                for base in ([] if d_codes else salt_bases(name)):
                    d_codes = sorted(self.primary_name_index().get(base, set()))
                    if d_codes:
                        mapped_by = "name_salt"
                        break
                if d_codes:
                    self.name_matched.setdefault(f"{src}|{m.get('ingr_name_kor', '')}", set()).update(d_codes)
                if mapped_by == "name_salt":      # 원래 원료명('로페라미드염산염')을 별칭으로 남겨 약 이름 사전·라벨 연결에서 찾게 함
                    for c in d_codes:
                        self.ingredients[c]["aliases"].add(m.get("ingr_name_kor", ""))
            if d_codes:
                targets, mapped = d_codes, True
                self.stats[{"code_map": "CONTAINS_D코드연결", "name": "CONTAINS_이름매칭연결"}.get(
                    mapped_by, "CONTAINS_염이름매칭연결")] += 1
            else:
                key = f"M:{src}" if src else f"N:{m.get('ingr_name_kor', '')}"
                if key in ("M:", "N:"):
                    continue
                self.add_ingredient(key, m.get("ingr_name_kor", ""), m.get("ingr_name_eng", ""), False)
                targets, mapped = [key], False
                self.stats["CONTAINS_DUR외성분"] += 1
            for code in targets:
                self.contains[(seq, code)] = {
                    "item_seq": seq, "code": code, "src_code": src, "mapped_to_dur": mapped,
                    "mapped_by": mapped_by if mapped else "",
                    "amount": m.get("amount", ""), "unit": m.get("unit", ""),
                }

    # ── Neo4j 적재용 행 변환 ───────────────
    def rows(self) -> dict[str, list[dict]]:
        ingredients = [{**v, "aliases": sorted(v["aliases"])} for v in self.ingredients.values()]
        for r in ingredients:
            r["dose_limits"] = sorted(self.dose_limits.get(r["code"], []))
            r["term_limits"] = sorted(self.term_limits.get(r["code"], []))

        pairs = []
        for (lo, hi), e in self.pairs.items():
            reasons = [r for r, _ in sorted(e["reasons"].items(), key=lambda kv: kv[1], reverse=True)]
            dates = sorted(e["dates"])
            pairs.append({
                "lo": lo, "hi": hi,
                "reasons": reasons,
                "latest_reason": reasons[0] if reasons else "",
                "conditions": sorted(e["conditions"]),
                "variants": sorted(e["variants"]),
                "first_notified": dates[0] if dates else "",
                "last_notified": dates[-1] if dates else "",
                "n_records": e["n_records"],
            })

        restrictions = []
        for (code, group), e in self.restrictions.items():
            restrictions.append({
                "code": code, "group": group, "level": e["level"], "dur_type": e["dur_type"],
                "pregnancy_grade": min(e["grades"]) if e["grades"] else None,     # 1등급이 가장 엄격
                # 연령: 알려진 기준 중 가장 넓은 범위, 기준을 모르는 레코드가 있으면 age_unknown=True
                "max_age_months": max(e["ages"]) if e["ages"] else None,
                "age_unknown": e["age_unknown"],
                "age_bases": sorted(e["age_bases"]),
                "reasons": sorted(e["reasons"]),
                "remarks": sorted(e["remarks"]),
                "forms": sorted(e["forms"]),
            })

        effects = [{"code": c, "effect": eff, "series": sorted(s)} for (c, eff), s in self.effects.items()]
        return {
            "ingredients": ingredients,
            "drugs": list(self.drugs.values()),
            "contains": list(self.contains.values()),
            "pairs": pairs,
            "restrictions": restrictions,
            "effects": effects,
            "product_flags": [{"item_seq": seq, "group": grp, "ingr_codes": sorted(codes)}
                              for (seq, grp), codes in self.product_flags.items()],
            "label_age": list(self.label_ages.values()),
        }


LABEL_AGE_SOURCE = {"permit": "식약처 허가정보 (제품 주의사항)", "easy": "식약처 e약은요 (제품 주의사항)"}
LABEL_USAGE_SOURCE = {"permit": "식약처 허가정보 (제품 용법)", "easy": "식약처 e약은요 (제품 용법)"}


def label_age_row(seq: str, product: dict, easy_text: str = "") -> dict:
    """제품별 연령 금기 (#160, label_age.RULE_VERSION) + 용법 대상 연령 (#175, label_age.USAGE_RULE_VERSION).
    없으면 값이 모두 None (다시 적재할 때 지워지게)"""
    sections = product.get("sections") or {}
    lim = label_age.best_limit(sections.get("caution") or "", easy_text)
    use = label_age.usage_limit(sections.get("usage") or "", easy_text)
    return {"item_seq": seq,
            "months": lim["months"] if lim else None,
            "level": lim["level"] if lim else None,
            "evidence": lim["evidence"] if lim else None,
            "source": LABEL_AGE_SOURCE[lim["source"]] if lim else None,
            "rule": label_age.RULE_VERSION if lim else None,
            "usage_months": use["months"] if use else None,
            "usage_evidence": use["evidence"] if use else None,
            "usage_source": LABEL_USAGE_SOURCE[use["source"]] if use else None,
            "usage_rule": label_age.USAGE_RULE_VERSION if use else None}


def label_age_rows(products: list[dict], easy_docs: list[dict] | None = None) -> list[dict]:
    easy = {meta(d).get("item_seq"): d.get("text") or "" for d in easy_docs or []}
    return [label_age_row(meta(p)["item_seq"], p, easy.get(meta(p)["item_seq"], ""))
            for p in products if meta(p).get("item_seq")]


# ─────────────────────────────────────
# Neo4j 쿼리
# ─────────────────────────────────────
CONSTRAINTS = [
    "CREATE CONSTRAINT ingredient_code IF NOT EXISTS FOR (i:Ingredient) REQUIRE i.code IS UNIQUE",
    "CREATE CONSTRAINT drug_item_seq IF NOT EXISTS FOR (d:Drug) REQUIRE d.item_seq IS UNIQUE",
    "CREATE CONSTRAINT patient_group_code IF NOT EXISTS FOR (g:PatientGroup) REQUIRE g.code IS UNIQUE",
    "CREATE CONSTRAINT effect_group_name IF NOT EXISTS FOR (e:EffectGroup) REQUIRE e.name IS UNIQUE",
    "CREATE CONSTRAINT drug_class_name IF NOT EXISTS FOR (c:DrugClass) REQUIRE c.name IS UNIQUE",
    "CREATE INDEX ingredient_name_kor IF NOT EXISTS FOR (i:Ingredient) ON (i.name_kor)",
    "CREATE INDEX drug_name IF NOT EXISTS FOR (d:Drug) ON (d.name)",
]

Q = {
    "ingredients": """
        UNWIND $rows AS r
        MERGE (i:Ingredient {code: r.code})
        SET i.name_kor = r.name_kor, i.name_eng = r.name_eng, i.aliases = r.aliases,
            i.in_dur = r.in_dur, i.dose_limits = r.dose_limits, i.term_limits = r.term_limits""",
    "drugs": """
        UNWIND $rows AS r
        MERGE (d:Drug {item_seq: r.item_seq})
        SET d.name = r.name, d.name_eng = r.name_eng, d.manufacturer = r.manufacturer,
            d.etc_otc = r.etc_otc, d.is_otc = r.is_otc, d.is_active = r.is_active,
            d.is_finished_drug = r.is_finished_drug, d.atc_code = r.atc_code,
            d.bar_codes = r.bar_codes, d.official_url = r.official_url""",
    "label_age": """
        UNWIND $rows AS r
        MATCH (d:Drug {item_seq: r.item_seq})
        SET d.label_min_age_months = r.months, d.label_age_level = r.level,
            d.label_age_evidence = r.evidence, d.label_age_source = r.source, d.label_age_rule = r.rule,
            d.label_usage_min_age_months = r.usage_months, d.label_usage_evidence = r.usage_evidence,
            d.label_usage_source = r.usage_source, d.label_usage_rule = r.usage_rule""",
    "contains": """
        UNWIND $rows AS r
        MATCH (d:Drug {item_seq: r.item_seq})
        MATCH (i:Ingredient {code: r.code})
        MERGE (d)-[c:CONTAINS]->(i)
        SET c.src_code = r.src_code, c.mapped_to_dur = r.mapped_to_dur, c.mapped_by = r.mapped_by,
            c.amount = r.amount, c.unit = r.unit""",
    "pairs": f"""
        UNWIND $rows AS r
        MATCH (a:Ingredient {{code: r.lo}})
        MATCH (b:Ingredient {{code: r.hi}})
        MERGE (a)-[e:CONTRAINDICATED_WITH]->(b)
        SET e.reasons = r.reasons, e.latest_reason = r.latest_reason, e.conditions = r.conditions,
            e.variants = r.variants, e.first_notified = r.first_notified, e.last_notified = r.last_notified,
            e.n_records = r.n_records, e.level = 'ban',
            e.source = '{DUR_SOURCE}', e.source_url = '{DUR_SOURCE_URL}'""",
    "restrictions": f"""
        UNWIND $rows AS r
        MATCH (i:Ingredient {{code: r.code}})
        MATCH (g:PatientGroup {{code: r.group}})
        MERGE (i)-[e:RESTRICTED_FOR]->(g)
        SET e.level = r.level, e.dur_type = r.dur_type, e.pregnancy_grade = r.pregnancy_grade,
            e.max_age_months = r.max_age_months, e.age_unknown = r.age_unknown, e.age_bases = r.age_bases,
            e.reasons = r.reasons, e.remarks = r.remarks, e.forms = r.forms,
            e.source = '{DUR_SOURCE}', e.source_url = '{DUR_SOURCE_URL}'""",
    "effects": f"""
        UNWIND $rows AS r
        MATCH (i:Ingredient {{code: r.code}})
        MERGE (g:EffectGroup {{name: r.effect}})
        MERGE (i)-[e:BELONGS_TO]->(g)
        SET e.series = r.series, e.source = '{DUR_SOURCE}', e.source_url = '{DUR_SOURCE_URL}'""",
}
# 노드를 먼저, 관계를 나중에 (MATCH 대상이 있어야 하므로 순서 중요)
Q["product_flags"] = """
        UNWIND $rows AS r
        MATCH (d:Drug {item_seq: r.item_seq})
        MATCH (g:PatientGroup {code: r.group})
        MERGE (d)-[f:DUR_FLAGGED]->(g)
        SET f.ingr_codes = r.ingr_codes, f.source = '식약처 DUR 품목정보',
            f.source_url = 'https://www.data.go.kr/data/15059486/openapi.do'"""

# 허가정보 '병용 주의' (DUR 병용금기에 없는 상호작용). DUR 간선이 있는 쌍은 만들지 않음 (DUR이 우선)
Q["label_caution"] = f"""
        UNWIND $rows AS r
        MATCH (a:Ingredient {{code: r.lo}})
        MATCH (b:Ingredient {{code: r.hi}})
        WHERE NOT (a)-[:CONTRAINDICATED_WITH]-(b)
        MERGE (a)-[e:INTERACTS_CAUTION]->(b)
        SET e.level = 'caution', e.severity = r.severity, e.relations = r.relations, e.effects = r.effects,
            e.evidence = r.evidence, e.evidence_from = r.evidence_from, e.evidence_seq = r.evidence_seq, e.support = r.support,
            e.reviewed = r.reviewed, e.confidence = r.confidence, e.item_seqs = r.item_seqs, e.rule_version = r.rule_version,
            e.source = '{LABEL_SOURCE}', e.source_url = '{LABEL_SOURCE_URL}'"""

# 약효 계열 (#142): 계열 노드, 성분 소속, 성분 문서가 적은 계열 경고 (직접 성분 관계와 따로)
Q["drug_classes"] = """
        UNWIND $rows AS r
        MERGE (c:DrugClass {name: r.name})
        SET c.aliases = r.aliases, c.atc = r.atc, c.exclude_atc = r.exclude_atc, c.basis = r.basis, c.n_members = r.n_members,
            c.judge = r.judge,
            c.source = 'WHO ATC + 식약처 허가정보 ATC_CODE (data/drug_classes.json)'"""
Q["member_of"] = """
        UNWIND $rows AS r
        MATCH (i:Ingredient {code: r.code})
        MATCH (c:DrugClass {name: r.cls})
        MERGE (i)-[m:MEMBER_OF]->(c)
        SET m.atc = r.atc, m.by = r.by"""
Q["label_class"] = f"""
        UNWIND $rows AS r
        MATCH (i:Ingredient {{code: r.code}})
        MATCH (c:DrugClass {{name: r.cls}})
        MERGE (i)-[e:INTERACTS_CAUTION_CLASS]->(c)
        SET e.level = 'caution', e.severity = r.severity, e.relations = r.relations, e.effects = r.effects,
            e.evidence = r.evidence, e.evidence_seq = r.evidence_seq, e.support = r.support, e.reviewed = r.reviewed,
            e.confidence = r.confidence, e.exclude = r.exclude, e.item_seqs = r.item_seqs, e.rule_version = r.rule_version,
            e.source = '{LABEL_SOURCE}', e.source_url = '{LABEL_SOURCE_URL}'"""

LOAD_ORDER = ["ingredients", "drugs", "label_age", "contains", "pairs", "restrictions", "effects", "product_flags", "label_caution",
              "drug_classes", "member_of", "label_class"]


def clear_label_caution(session):
    """INTERACTS_CAUTION은 파생 데이터 → 매번 지우고 다시 만듦 (규칙·검수가 바뀌면 빠진 쌍이 남지 않게)"""
    total = 0
    while True:
        c = session.run("MATCH ()-[e:INTERACTS_CAUTION]->() WITH e LIMIT 10000 DELETE e RETURN count(*) AS c").single()["c"]
        total += c
        if c == 0:
            break
    logger.info(f"  기존 INTERACTS_CAUTION {total:,}개 삭제")


def clear_classes(session):
    """계열 노드·MEMBER_OF·INTERACTS_CAUTION_CLASS도 파생 데이터 → 지우고 다시 만듦"""
    total = 0
    while True:
        c = session.run("MATCH (c:DrugClass) WITH c LIMIT 1000 DETACH DELETE c RETURN count(*) AS c").single()["c"]
        total += c
        if c == 0:
            break
    logger.info(f"  기존 DrugClass {total:,}개 삭제 (MEMBER_OF·INTERACTS_CAUTION_CLASS 함께)")


def reset(session):
    total = 0
    while True:
        c = session.run("MATCH (n) WITH n LIMIT 10000 DETACH DELETE n RETURN count(*) AS c").single()["c"]
        total += c
        if c == 0:
            break
    logger.info(f"  기존 노드 {total}개 삭제")


def write(session, name: str, rows: list[dict]):
    for i in range(0, len(rows), BATCH):
        session.run(Q[name], rows=rows[i:i + BATCH]).consume()
    logger.info(f"  ✅ {name:13} {len(rows):>7,}건")


def verify(session):
    logger.info("─" * 60)
    for r in session.run("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY n DESC"):
        logger.info(f"  노드 {r['label']:14} {r['n']:>8,}")
    for r in session.run("MATCH ()-[e]->() RETURN type(e) AS t, count(*) AS n ORDER BY n DESC"):
        logger.info(f"  관계 {r['t']:22} {r['n']:>8,}")

    r = session.run("""
        MATCH (d:Drug) WHERE d.is_otc AND d.is_active AND d.is_finished_drug
        OPTIONAL MATCH (d)-[c:CONTAINS]->()
        WITH d, count(c) AS n_all, sum(CASE WHEN c.mapped_to_dur THEN 1 ELSE 0 END) AS n_dur
        RETURN count(d) AS total,
               sum(CASE WHEN n_all > 0 THEN 1 ELSE 0 END) AS with_ingr,
               sum(CASE WHEN n_dur > 0 THEN 1 ELSE 0 END) AS with_dur""").single()
    t = max(r["total"], 1)
    logger.info(f"  유효 완제 일반의약품 {r['total']:,}개 | 성분 연결 {r['with_ingr']:,} ({r['with_ingr'] / t * 100:.1f}%)"
                f" | DUR 성분 포함 {r['with_dur']:,} ({r['with_dur'] / t * 100:.1f}%)")

    sample = session.run("""
        MATCH (a:Ingredient {name_kor:'이트라코나졸'})-[e:CONTRAINDICATED_WITH]-(b:Ingredient {name_kor:'심바스타틴'})
        RETURN e.latest_reason AS reason, e.conditions AS cond""").single()
    logger.info(f"  샘플 이트라코나졸–심바스타틴: {dict(sample) if sample else '없음 ⚠️'}")
    sample = session.run("""
        MATCH (a:Ingredient)-[e:INTERACTS_CAUTION]-(b:Ingredient)
        WHERE a.name_kor = '이부프로펜' AND b.name_kor STARTS WITH '와파린'
        RETURN e.severity AS severity, e.support AS support, e.reviewed AS reviewed, e.evidence[0] AS evidence""").single()
    logger.info(f"  샘플 이부프로펜–와파린(병용 주의): {dict(sample) if sample else '없음 (label_interactions 적재 확인)'}")
    r = session.run("""
        MATCH (c:DrugClass) OPTIONAL MATCH (c)<-[m:MEMBER_OF]-()
        WITH count(DISTINCT c) AS classes, count(m) AS members
        OPTIONAL MATCH ()-[e:INTERACTS_CAUTION_CLASS]->()
        RETURN classes, members, count(e) AS class_edges""").single()
    logger.info(f"  계열 {r['classes']:,}개 · MEMBER_OF {r['members']:,} · INTERACTS_CAUTION_CLASS {r['class_edges']:,}")
    sample = session.run("""
        MATCH (w:Ingredient)-[:MEMBER_OF]->(c:DrugClass {name: '항응고제'})<-[e:INTERACTS_CAUTION_CLASS]-(i:Ingredient)
        WHERE w.name_kor STARTS WITH '와파린'
        RETURN count(DISTINCT i) AS n, collect(DISTINCT i.name_kor)[..5] AS some""").single()
    logger.info(f"  샘플 와파린이 든 계열(항응고제)을 문서에 적은 성분: {dict(sample) if sample else '없음'}")
    r = session.run("""
        MATCH (d:Drug) WHERE d.label_min_age_months IS NOT NULL
        RETURN count(d) AS n, sum(CASE WHEN d.is_otc THEN 1 ELSE 0 END) AS otc,
               sum(CASE WHEN d.label_age_level = 'ban' THEN 1 ELSE 0 END) AS ban""").single()
    logger.info(f"  허가정보 연령 금기 제품 {r['n']:,}개 (일반 {r['otc']:,} · 금지 {r['ban']:,})")
    r = session.run("""
        MATCH (d:Drug) WHERE d.label_usage_min_age_months IS NOT NULL
        RETURN count(d) AS n, sum(CASE WHEN d.is_otc THEN 1 ELSE 0 END) AS otc""").single()
    logger.info(f"  용법 대상 연령 제품 {r['n']:,}개 (일반 {r['otc']:,}) (#175)")
    for name in ("타이레놀정500밀리그람", "타이레놀산500", "어린이타이레놀현탁액"):
        sample = session.run("""
            MATCH (d:Drug) WHERE replace(d.name, ' ', '') STARTS WITH $name AND d.is_active
            RETURN d.name AS name, d.label_min_age_months AS months, d.label_age_level AS level,
                   d.label_usage_min_age_months AS usage_months
            ORDER BY size(d.name) LIMIT 1""", name=name).single()
        logger.info(f"  샘플 연령 금기 {name}: {dict(sample) if sample else '없음'}")
    logger.info("─" * 60)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="그래프 전체 삭제 후 재적재")
    parser.add_argument("--local", action="store_true",
                        help="로컬 Docker Neo4j(bolt://localhost:7687)에 적재 (.env의 AuraDB 대신). "
                             "비밀번호는 NEO4J_LOCAL_PASSWORD, 없으면 neo4j111")
    parser.add_argument("--only-label", action="store_true",
                        help="허가정보 병용 주의(INTERACTS_CAUTION)와 약효 계열(DrugClass·MEMBER_OF·INTERACTS_CAUTION_CLASS)만 "
                             "지우고 다시 적재 (나머지 그래프는 그대로)")
    parser.add_argument("--skip-label", action="store_true", help="INTERACTS_CAUTION·약효 계열 적재 안 함")
    parser.add_argument("--only-label-age", action="store_true",
                        help="허가정보 제품별 연령 금기(Drug.label_min_age_months 등)와 용법 대상 연령(label_usage_min_age_months, #175)만 다시 계산해 적재 (#160)")
    args = parser.parse_args()

    logger.info("=" * 50)
    logger.info("[GRAPH 1] Silver → Neo4j 적재 시작")
    logger.info("=" * 50)

    only = args.only_label or args.only_label_age
    if args.only_label_age:
        logger.info("① Silver 로드 (drug_permit·public_drug만, 연령 금기)")
        rows = {"label_age": label_age_rows(latest_items("silver/drugs/drug_permit/"),
                                            latest_items("silver/drugs/public_drug/"))}
    elif args.only_label:
        logger.info("① Silver 로드 (label_interactions만)")
        docs = label_docs()
        rows = {"label_caution": label_caution_rows(docs), **class_rows(docs)}
    else:
        rows = load_all_rows(skip_label=args.skip_label)

    logger.info("③ Neo4j 적재")
    if args.local:
        uri, user, pw = (os.getenv("NEO4J_LOCAL_URI", "bolt://localhost:7687"), "neo4j",
                         os.getenv("NEO4J_LOCAL_PASSWORD", "neo4j111"))
    else:
        uri, user, pw = (os.getenv("NEO4J_URI", "bolt://localhost:7687"), os.getenv("NEO4J_USER", "neo4j"),
                         os.getenv("NEO4J_PASSWORD", "password1234"))
    logger.info(f"   대상: {uri}")
    driver = GraphDatabase.driver(uri, auth=(user, pw))
    try:
        with driver.session() as s:
            if args.reset and not only:
                reset(s)
            for c in CONSTRAINTS:
                s.run(c).consume()
            if not only:
                s.run("UNWIND $rows AS r MERGE (g:PatientGroup {code: r.code}) SET g.name = r.name",
                      rows=PATIENT_GROUPS).consume()
            for name in LOAD_ORDER:
                if name not in rows:
                    continue
                if name == "label_caution":
                    clear_label_caution(s)
                if name == "drug_classes":
                    clear_classes(s)
                write(s, name, rows[name])
            verify(s)
    finally:
        driver.close()
    if not only and LAST_GRAPH is not None:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "pipeline"))
        import load_report  # noqa: E402  (gold/reports/<RUN_DATE>/graph_load_<target>.json, #191)
        load_report.write(LAST_GRAPH, "local" if args.local else "aura")
    logger.info(f"🎉 적재 완료 → {uri}" + (" (Browser: http://localhost:7474)" if "localhost" in uri else " (Aura 콘솔 Query 화면)"))


LAST_GRAPH: "GraphData | None" = None   # load_all_rows가 만든 GraphData (적재 리포트용, #191)


def load_all_rows(skip_label: bool = False) -> dict:
    logger.info("① Silver 로드")
    dur_types = ["combination_ban", "pregnancy_ban", "age_specific_ban", "elderly_caution",
                 "dose_caution", "dosing_period_caution", "effect_duplicate"]
    by_type = {t: latest_items(f"silver/dur_ingredient/{t}/") for t in dur_types}
    code_map = latest_items("silver/dur_ingredient/code_map/")
    products = latest_items("silver/drugs/drug_permit/")
    ingr_rows = latest_items("silver/drug_ingredients/")
    product_dur = {t: latest_items(f"silver/dur_interactions/{t}/") for t in TYPE_TO_GROUP}

    logger.info("② 그래프 데이터 구성")
    global LAST_GRAPH
    g = LAST_GRAPH = GraphData()
    g.build_dur(by_type)
    g.build_code_map(code_map)
    g.build_permit(products, ingr_rows)
    g.label_ages = {r["item_seq"]: r for r in label_age_rows(products, latest_items("silver/drugs/public_drug/"))}
    g.build_product_flags(product_dur)
    rows = g.rows()
    for k, v in g.stats.items():
        logger.info(f"  {k}: {v:,}")
    if g.name_matched:
        many = sum(1 for ds in g.name_matched.values() if len(ds) > 1)
        logger.info(f"  이름으로 DUR 성분에 연결한 원료 {len(g.name_matched):,}종 (여러 D코드 {many}종) 예: "
                    + ", ".join(f"{k.split('|', 1)[1]}→{'/'.join(sorted(v))}" for k, v in list(g.name_matched.items())[:8]))
    amb = sum(1 for ds in g.m2d.values() if len(ds) > 1)
    if amb:
        logger.warning(f"  원료코드 {amb}종이 여러 D코드에 매핑됨 → 모두 연결 (안전 측 처리)")

    if not skip_label:
        docs = label_docs()
        rows["label_caution"] = label_caution_rows(docs)
        rows.update(class_rows(docs))
    return rows


def class_rows(docs: list[dict] | None = None) -> dict:
    nodes, members = drug_class_rows()
    if not nodes:
        logger.warning("  silver/drug_classes 없음 → 약효 계열 적재 건너뜀 (etl_label_interaction.py --upload 확인)")
        return {}
    return {"drug_classes": nodes, "member_of": members, "label_class": label_class_rows(docs)}


if __name__ == "__main__":
    main()