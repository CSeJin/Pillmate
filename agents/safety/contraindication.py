from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Set, Tuple

from agents.pipeline.drug_lexicon import ingredients_in_text, ingredients_of_name
from agents.safety.safety_rules import active_rules, rule_hits
from agents.integrations.graph_client import DrugGraphClient
from agents.integrations.safety_de import merge_assess_into_contraindication, run_neo4j_assess
from agents.integrations.types import DataBackend
from agents.core.models import Drug, UserInput
from agents.safety.safety import evaluate_drug_safety


def _norm(text: str) -> str:
    return (text or "").strip().lower()


def _compact(text: str) -> str:
    """성분·제품명 비교용: 공백 제거 + 소문자 ('이부 프로펜' == '이부프로펜')."""
    return "".join((text or "").split()).lower()


def ingredients_of_candidate(candidate: Drug, graph_client: DrugGraphClient | None = None) -> List[str]:
    """후보 약의 성분 이름. drugs.json에 없으면(벡터 검색으로 온 약) Neo4j CONTAINS에서 찾는다."""
    names = [str(x) for x in candidate.ingredient if x]
    if names or graph_client is None or graph_client.backend == DataBackend.DISABLED:
        return names
    try:
        status = graph_client.check_status(candidate.drug_id)
    except Exception:
        return names
    return [str(i.get("name")) for i in (status.get("ingredients") or []) if isinstance(i, dict) and i.get("name")]


_NO_ALLERGY = {"", "없음", "모름", "없어요"}

# 이름은 다르지만 같은 성분으로 봐야 하는 쌍 (광학이성질체 등). 계열 단위 교차 알레르기는 6단계 계열 매핑에서 다룬다
_SAME_SUBSTANCE = {
    "이부프로펜": ("덱시부프로펜",),
    "덱시부프로펜": ("이부프로펜",),
}


def allergy_hits(allergies: List[str], ingredients: List[str], product_name: str = "") -> List[str]:
    """사용자 알레르기 중 후보 약의 성분(또는 제품명)에 해당하는 것.

    '이부프로펜' 알레르기 ↔ 성분 '이부프로펜' / '덱시부프로펜'처럼 이름이 포함 관계면 해당으로 본다.
    경고문 글자만 보던 기존 검사는 성분명이 경고문에 없으면 놓쳤다 (평가 saf-01).
    """
    ings = [_compact(i) for i in ingredients if _compact(i)]
    product = _compact(product_name)
    hits = []
    for allergy in allergies:
        a = _compact(allergy)
        if not a or a in _NO_ALLERGY:
            continue
        stated = (a, *(_compact(x) for x in ingredients_in_text(a)))     # "타이레놀" → 아세트아미노펜 (#83)
        names = (*stated, *(_compact(x) for n in stated for x in _SAME_SUBSTANCE.get(n, ())))
        if any(n in i or (len(i) >= 2 and i in n) for n in names for i in ings) \
                or (product and any(n in product for n in names)):
            hits.append(allergy)
    return hits


def allergy_excluded(user_input: UserInput, drug: Drug) -> bool:
    """알레르기 때문에 어차피 제외될 약인지. 검색에서 미리 빼고 대체 성분을 채운다 (#83).
    성분을 모르는 약은 남겨 두고 check_drug_contraindication이 판정한다."""
    if not any(_compact(a) not in _NO_ALLERGY for a in user_input.allergies):
        return False
    if allergy_hits(user_input.allergies, drug.ingredient, drug.name_ko):
        return True
    only_allergies = UserInput(symptoms=[], allergies=list(user_input.allergies))
    return bool(drug.ingredient) and bool(rule_hits(only_allergies, drug.ingredient, drug))


@dataclass
class ContraindicationCheck:
    drug_id: str
    drug_name: str
    risk_level: str
    warnings: List[str] = field(default_factory=list)
    blocked: bool = False
    penalty: float = 0.0
    safety_backend: str = DataBackend.LEGACY_JSON.value
    neo4j_verdict: str | None = None
    de_safety_verified: bool = True
    # 앞에서 물어보기만 한 약과 겹치는 성분: (물어본 약, 후보의 성분 이름들). 제외하지 않고 뒤로 보낸다 (#109)
    discussed_overlap: List[Tuple[str, List[str]]] = field(default_factory=list)
    # 주의(감점) 원인: current_drug(복용약·물어본 약과 병용 주의) / condition(기저질환·음주·나이·임신) / allergy (#120)
    caution_causes: List[str] = field(default_factory=list)


def _current_drug_lookup(drugs: List[Drug]) -> Dict[str, Drug]:
    lookup: Dict[str, Drug] = {}
    for drug in drugs:
        lookup[_norm(drug.drug_id)] = drug
        lookup[_norm(drug.name_ko)] = drug
        if drug.name_en:
            lookup[_norm(drug.name_en)] = drug
    return lookup


def _extract_current_ingredients(user_input: UserInput, drugs: List[Drug]) -> Set[str]:
    """실제로 먹고 있는 약의 성분. 앞에서 물어보기만 한 약(discussed_drug_names)은 뺀다 (#109)."""
    discussed = {_norm(n) for n in user_input.discussed_drug_names}
    names = [n for n in user_input.current_drug_names if _norm(n) not in discussed]
    return _ingredients_of(user_input.current_drug_ids + names, drugs)


def _ingredients_of(keys: List[str], drugs: List[Drug]) -> Set[str]:
    lookup = _current_drug_lookup(drugs)
    ingredients: Set[str] = set()
    for key in keys:
        # "타이레놀"처럼 카탈로그 제품명과 다른 표기도 성분으로 푼다 (#55)
        ingredients.update(_norm(i) for i in ingredients_of_name(key))
        drug = lookup.get(_norm(key))
        if drug:
            for ingredient in drug.ingredient:
                ingredients.add(_norm(ingredient))
    return ingredients


def check_drug_contraindication(
    user_input: UserInput,
    candidate: Drug,
    all_drugs: List[Drug],
    *,
    graph_client: DrugGraphClient | None = None,
    fallback_legacy: bool = True,
) -> ContraindicationCheck:
    """후보 약 하나에 대해 병용금기/중복성분/사용자 상태 위험을 검사한다."""

    base_safety = evaluate_drug_safety(user_input, candidate)
    warnings = base_safety.interaction_warnings + base_safety.contraindication_warnings
    penalty = 0.0
    blocked = False

    if base_safety.interaction_warnings:
        penalty += 4.0
        blocked = True
    causes: List[str] = []
    if base_safety.contraindication_warnings:
        penalty += 3.0
        for w in base_safety.contraindication_warnings:
            causes.append("allergy" if "알레르기" in w else "condition")

    current_ingredients = _extract_current_ingredients(user_input, all_drugs)
    candidate_ingredients = {_norm(item) for item in candidate.ingredient}
    duplicated = sorted(current_ingredients & candidate_ingredients)
    if duplicated:
        warnings.append(f"현재 복용약과 중복 성분 감지: {', '.join(duplicated)}")
        penalty += 3.0
        blocked = True   # 이미 먹는 성분은 추천하지 않는다 (#55)

    # 물어보기만 한 약과 겹치는 성분은 제외하지 않고 표시만 한다: 재정렬·추천에서 뒤로, 답변에 안내 (#109)
    # 벡터 검색으로 온 후보는 성분이 비어 있을 수 있어 그래프에서 찾는다 (물어본 약이 있을 때만)
    discussed_overlap: List[Tuple[str, List[str]]] = []
    cand_names = ingredients_of_candidate(candidate, graph_client) if user_input.discussed_drug_names else []
    for name in user_input.discussed_drug_names:
        theirs = _ingredients_of([name], all_drugs) - current_ingredients
        hit = [i for i in cand_names if _norm(i) in theirs]
        if hit:
            discussed_overlap.append((name, hit))
            warnings.append(f"앞에서 물어보신 {name}와(과) 중복 성분: {', '.join(hit)}")

    forbidden: set[str] = set()
    for chunk in candidate.child_chunks:
        for item in chunk.metadata.get("forbidden_conditions", []) or []:
            forbidden.add(_norm(str(item)))

    for condition in user_input.conditions:
        condition_norm = _norm(condition)
        if not condition_norm or condition_norm == _norm("없음"):
            continue
        if condition_norm == _norm("음주") and _norm("음주") in forbidden:
            warnings.append(
                f"{candidate.name_ko}: 음주 시 복용 전 약사 상담을 권장합니다."
            )
            penalty += 0.5
            continue
        if any(condition_norm in f or f in condition_norm for f in forbidden if f):
            penalty += 2.0
            causes.append("condition")
            warnings.append(
                f"사용자 상태 '{condition}' 관련 금기/주의 성분이 있습니다."
            )

    if penalty >= 4.0:
        risk_level = "high"
    elif penalty >= 2.0:
        risk_level = "medium"
    else:
        risk_level = "low"

    safety_backend = DataBackend.LEGACY_JSON
    neo4j_verdict: str | None = None
    de_safety_verified = True

    if graph_client is not None and graph_client.backend != DataBackend.DISABLED:
        assess_outcome = run_neo4j_assess(graph_client, user_input, candidate, all_drugs)
        (
            blocked,
            penalty,
            warnings,
            risk_level,
            merged_backend,
            _notes,
            de_safety_verified,
        ) = merge_assess_into_contraindication(
            blocked,
            penalty,
            warnings,
            risk_level,
            assess_outcome,
            fallback_legacy=fallback_legacy,
        )
        if assess_outcome.payload:
            neo4j_verdict = str(assess_outcome.payload.get("verdict") or "")
            if neo4j_verdict.upper() == "CAUTION":   # 환자군 제한은 상태, 나머지는 함께 먹는 약 때문 (#120)
                for f in assess_outcome.payload.get("findings") or []:
                    causes.append("condition" if f.get("type") == "restriction" else "current_drug")
        if merged_backend not in (DataBackend.LEGACY_JSON, DataBackend.DISABLED):
            safety_backend = merged_backend
        elif assess_outcome.attempted_neo4j and not assess_outcome.ok:
            safety_backend = DataBackend.UNAVAILABLE

    # 알레르기 성분은 다른 판정과 상관없이 추천에서 제외한다 (Neo4j 병합 뒤에 적용해 덮어써지지 않게)
    # 알레르기가 있을 때만 성분을 조회한다 (없으면 후보마다 그래프 질의가 늘어 느려짐)
    allergies = [a for a in user_input.allergies if _compact(a) not in _NO_ALLERGY]
    risky = bool(active_rules(user_input))     # 성분 조회는 필요할 때 한 번만
    ingredients = ingredients_of_candidate(candidate, graph_client) if allergies or risky else []
    hits = allergy_hits(allergies, ingredients, candidate.name_ko) if allergies else []
    if hits:
        warnings.append(f"알레르기 성분 포함: {', '.join(hits)} → 추천 제외")
        blocked = True
        penalty += 5.0
        risk_level = "high"

    # 복용약과 병용 주의(높음)인 약은 감점이 아니라 제외 (#63). 계열 경유(class_caution, #143)는 검수 전 계열 경고라
    # 제외하지 않고 주의 안내만 (직접 관계만 제외)
    if neo4j_verdict and any(f.get("type") not in ("restriction", "class_caution")
                             and (f.get("level") == "ban" or f.get("severity") == "high")
                             for f in assess_outcome.payload.get("findings") or []):
        warnings.append("복용 중인 약과 병용 주의(높음) → 추천 제외")
        blocked = True
        risk_level = "high"

    # 제품 용법이 이 나이를 대상으로 하지 않는 약 (#175: 7세에게 '만 12세 이상' 용법의 타이레놀산500)은 판정은 주의지만 추천에서 제외
    if neo4j_verdict and any(f.get("type") == "restriction" and f.get("level") == "usage" and f.get("applies") is True
                             for f in assess_outcome.payload.get("findings") or []):
        warnings.append("이 나이는 제품 용법의 대상 연령 밖 → 추천 제외")
        blocked = True

    # 기저질환·계열 알레르기 금기 성분 (data/safety_rules.json, #63)
    by_rule = rule_hits(user_input, ingredients, candidate) if risky else []
    if by_rule:
        warnings.append(f"{', '.join(by_rule)} 금기 성분 → 추천 제외")
        blocked = True
        penalty += 5.0
        risk_level = "high"

    return ContraindicationCheck(
        drug_id=candidate.drug_id,
        drug_name=candidate.name_ko,
        risk_level=risk_level,
        warnings=warnings,
        blocked=blocked,
        penalty=penalty,
        safety_backend=safety_backend.value,
        neo4j_verdict=neo4j_verdict,
        de_safety_verified=de_safety_verified,
        discussed_overlap=discussed_overlap,
        caution_causes=list(dict.fromkeys(causes)),
    )


def check_all_contraindications(user_input: UserInput, candidates: List[Drug], all_drugs: List[Drug]) -> List[ContraindicationCheck]:
    return [check_drug_contraindication(user_input, drug, all_drugs) for drug in candidates]
