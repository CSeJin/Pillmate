from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from agents.pipeline.drug_lexicon import ingredients_in_text, names_in_text

from agents.integrations.types import DataBackend
from agents.core.models import Drug, UserInput


def normalize_key(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").strip().lower())


def item_seq_from_drug_id(drug_id: str) -> str:
    """drugs.json drug_id ↔ Neo4j item_seq (품목기준코드 9자리)."""
    return (drug_id or "").strip()


def build_symptom_queries(user_input: UserInput, user_text: str = "") -> List[str]:
    parts = [s.strip() for s in user_input.symptoms if s.strip()]
    text = _without_allergy(user_text, user_input.allergies)
    if text:
        parts.append(text)
    seen: set[str] = set()
    out: List[str] = []
    for p in parts:
        key = normalize_key(p)
        if key and key not in seen:
            seen.add(key)
            out.append(p)
    return out or ["일반의약품"]


def _without_allergy(text: str, allergies: List[str]) -> str:
    """알레르기 약 이름이 검색어에 남으면 그 성분 약만 찾아지므로 뺀다 (#83)."""
    stated = [a for a in allergies if a and a not in ("없음", "모름", "없어요")]
    if stated:
        names = {n for a in stated for n in (a, *ingredients_in_text(a), *(x for x, _ in names_in_text(a)))}
        for name in sorted(names, key=len, reverse=True):
            text = re.sub(re.escape(name) + r"\S*", " ", text)
        text = re.sub(r"(알레르기|알러지|과민)\S*(\s*있\S*)?", " ", text)
    return " ".join(text.split())


def lookup_drug_by_id(drugs: List[Drug], item_seq: str) -> Optional[Drug]:
    key = item_seq_from_drug_id(item_seq)
    for drug in drugs:
        if drug.drug_id == key:
            return drug
    return None


def lookup_drug_by_name(drugs: List[Drug], name: str) -> Optional[Drug]:
    norm = normalize_key(name)
    if not norm:
        return None
    for drug in drugs:
        if normalize_key(drug.name_ko) == norm:
            return drug
        if drug.name_en and normalize_key(drug.name_en) == norm:
            return drug
    for drug in drugs:
        if norm in normalize_key(drug.name_ko):
            return drug
    return None


def drug_from_de_row(row: dict, catalog: List[Drug]) -> Tuple[Drug, str]:
    """
    DE search_drugs 행 → Drug.
    catalog에 있으면 catalog Drug 사용, 없으면 최소 Drug 스텁(legacy 보조).
    반환: (drug, match_kind)  match_kind: catalog | stub
    """
    item_seq = str(row.get("item_seq") or "").strip()
    name = str(row.get("name") or "").strip() or item_seq or "unknown"

    if item_seq:
        found = lookup_drug_by_id(catalog, item_seq)
        if found:
            return found, "catalog"

    found = lookup_drug_by_name(catalog, name)
    if found:
        return found, "catalog"

    text = str(row.get("text") or "")[:500]
    stub = Drug(
        drug_id=item_seq or normalize_key(name),
        name_ko=name,
        name_en=None,
        ingredient=[],
        indications=text or "DE 검색 문서(로컬 catalog 미매칭)",
        dosage="",
        warnings="",
        category=None,
        updated_date=None,
        combination_contraindication=[],
        parent_text=text,
        child_chunks=[],
    )
    return stub, "stub"


def permit_usage(summary: str) -> str:
    """허가정보 요약 '구분: … | 효능: … | 용법: …'의 용법 (#100). 용법이 마지막 항목이고 앞에 ':'가 더 붙은 원문이 있다."""
    _, found, rest = (summary or "").partition("용법:")
    return rest.split(" | 주의")[0].strip().lstrip(":").strip() if found else ""


def enrich_from_de(drug: Drug, row: dict, *, vector=None, graph=None) -> Tuple[Drug, str]:
    """drugs.json에 없는 검색 후보(stub)를 DE 데이터로 채운다 (#24).

    성분: Neo4j CONTAINS (check_status). 효능·용법·주의사항: PostgreSQL 제품 문서 (get_drug_info).
    성분을 찾으면 match_kind "de" — 안전 검사(알레르기·병용·연령)를 할 수 있으므로 더 이상 stub으로 제외하지 않는다.
    성분을 못 찾으면 그대로 stub (검사할 수 없는 약은 추천하지 않는다).
    """
    item_seq = item_seq_from_drug_id(drug.drug_id)
    ingredients: List[str] = []
    atc_code = ""
    if graph is not None and item_seq:
        try:
            status = graph.check_status(item_seq)
            atc_code = str((status.get("drug") or {}).get("atc_code") or "")
            if status.get("status") == "CHECKABLE":
                ingredients = [str(i.get("name") or i.get("name_kor")) for i in status.get("ingredients") or []
                               if isinstance(i, dict) and (i.get("name") or i.get("name_kor"))]
        except Exception:
            ingredients = []
    if not ingredients:
        return drug, "stub"
    from agents.pipeline.efficacy_filter import fill_atc   # ATC가 없으면 같은 성분 제품에서 추정 (#121)
    atc_code, atc_inferred = fill_atc(item_seq, atc_code)

    sections: dict = {}
    if vector is not None and hasattr(vector, "get_drug_info"):
        try:
            sections = (vector.get_drug_info(item_seq) or {}).get("sections") or {}
        except Exception:
            sections = {}
    snippet = str(row.get("text") or "")
    indications = sections.get("efficacy") or sections.get("permit_summary") or snippet
    warnings = " ".join(x for x in (sections.get("caution"), sections.get("permit_caution"), sections.get("side_effect")) if x)
    from agents.safety.safety_rules import contraindication_items   # 순환 import 방지
    contraindications = contraindication_items(sections.get("permit_caution") or "") or None   # 못 읽으면 확인 못 함
    enriched = Drug(
        drug_id=drug.drug_id,
        name_ko=drug.name_ko,
        name_en=None,
        ingredient=ingredients,
        indications=indications[:2000],
        # e약은요 용법이 없는 제품(생약 제제·파스 등)은 허가정보 용법을 쓴다 (#100)
        dosage=(sections.get("usage") or permit_usage(sections.get("permit_summary") or ""))[:2000],
        label_usage=permit_usage(sections.get("permit_summary") or "")[:2000],
        warnings=warnings[:4000],
        easy_caution=" ".join(x for x in (sections.get("caution"), sections.get("side_effect")) if x)[:2000],
        label_caution=(sections.get("permit_caution") or "")[:8000],
        category=None,
        updated_date=None,
        combination_contraindication=[],   # 병용금기는 Neo4j가 판정한다
        parent_text=indications[:2000],
        child_chunks=[],
        label_contraindications=contraindications,
        atc_code=atc_code,
        atc_inferred=atc_inferred,
    )
    return enriched, "de"


_NO_MEDS = {"없음", "모름", "없어요"}


def resolve_current_item_seqs(
    user_input: UserInput,
    drugs: List[Drug],
    *,
    find_drug_fn=None,
) -> Tuple[List[str], List[str]]:
    """
    복용 중 약 → item_seq 목록.
    find_drug_fn: graph find_drug(query) -> list[dict] (선택)
    """
    seqs: List[str] = []
    notes: List[str] = []
    seen: set[str] = set()

    def add(seq: str, note: str = "") -> None:
        seq = (seq or "").strip()
        if not seq or seq in seen:
            return
        seen.add(seq)
        seqs.append(seq)
        if note:
            notes.append(note)

    for drug_id in user_input.current_drug_ids:
        if (drug_id or "").strip() in _NO_MEDS:      # 슬롯 답 "없어요"가 남긴 표시는 약이 아니다 (#89)
            continue
        add(item_seq_from_drug_id(drug_id), f"복용약 ID→item_seq: {drug_id}")

    for name in user_input.current_drug_names:
        name = (name or "").strip()
        if not name or name in _NO_MEDS:
            continue
        local = lookup_drug_by_name(drugs, name)
        if local:
            add(local.drug_id, f"복용약 이름(catalog): {name}")
            continue
        if find_drug_fn:
            try:
                hits = find_drug_fn(name) or []
            except Exception:
                hits = []
            if hits:
                add(str(hits[0].get("item_seq") or ""), f"복용약 이름(Neo4j find_drug): {name}")
                continue
        notes.append(f"복용약 '{name}' item_seq 미확인 — Neo4j assess가 불완전할 수 있음")

    return seqs, notes


def user_is_pregnant(user_input: UserInput) -> bool:
    for c in user_input.conditions:
        norm = normalize_key(c)
        if any(k in norm for k in ("임신", "임산", "pregnant")):
            return True
    return False


def format_backend_label(backend: DataBackend) -> str:
    return backend.value
