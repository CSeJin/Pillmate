"""증상과 효능군(ATC)이 맞지 않는 추천 후보를 거른다 (#88). 판단은 data/symptom_atc.json의 표가 한다."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

PATH = Path(__file__).resolve().parents[1] / "data" / "symptom_atc.json"


@lru_cache(maxsize=1)
def _data() -> dict:
    return json.loads(PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_groups() -> List[dict]:
    return [{**g, "re": re.compile(g["match"])} for g in _data()["groups"]]


@lru_cache(maxsize=1)
def _herbal() -> Tuple[re.Pattern, re.Pattern, int]:
    rule = _data()["herbal"]
    return re.compile(rule["name"]), re.compile(rule["ingredient"]), int(rule["substance_atc_len"])


HERB_PATH = PATH.with_name("herbal_ingredients.json")


@lru_cache(maxsize=1)
def herb_ingredients() -> frozenset:
    """한약재 성분 (de/scripts/checks/build_herbal_ingredients.py로 생성). 파일이 없으면 성분 판별을 하지 않는다."""
    try:
        rows = json.loads(HERB_PATH.read_text(encoding="utf-8"))["ingredients"]
    except FileNotFoundError:
        return frozenset()
    return frozenset(re.sub(r"\s+", "", i) for i in rows if i)


def is_herbal(name: str, atc_code: str, ingredients: Sequence[str] = ()) -> bool:
    """생약 제제로 보이는 제품 (#103): 한방 처방명 꼴의 이름이나 처방 엑스 성분, 또는 성분이 모두 한약재
    (처방명 꼴이 아닌 가스트큐정·지펙트세립 등) + 특정 성분이 아닌 ATC."""
    name_re, ingredient_re, substance_len = _herbal()
    if len((atc_code or "").strip()) >= substance_len:
        return False
    if name_re.search(name or "") or any(ingredient_re.search(i or "") for i in ingredients):
        return True
    herbs = herb_ingredients()
    ings = [re.sub(r"\s+", "", i or "") for i in ingredients if (i or "").strip()]
    return bool(herbs and ings) and all(i in herbs for i in ings)


def herbal_last(results: list) -> list:
    """생약 제제가 아닌 후보가 하나라도 있으면 생약 제제를 그 뒤로 보내고 표시한다 (각 묶음 안의 순서는 그대로).
    results: RetrievalResult 목록. 표시(deprioritized)는 재정렬(reranker)에서도 순서를 지키게 한다."""
    flags = [is_herbal(r.drug.name_ko, r.drug.atc_code, r.drug.ingredient) for r in results]
    if all(flags) or not any(flags):
        return list(results)
    for r, h in zip(results, flags):
        r.deprioritized = h
    return [r for r, h in zip(results, flags) if not h] + [r for r, h in zip(results, flags) if h]


def group_of(symptom: str) -> Optional[dict]:
    """증상 이름에 처음 맞는 묶음. 없으면 None."""
    return next((g for g in load_groups() if g["re"].search(symptom or "")), None)


@lru_cache(maxsize=1)
def _text_rules() -> List[dict]:
    rules = (_data().get("text_rules") or {}).get("rules") or []
    return [{**r, "res": [re.compile(m) for m in r["all"]], "nots": [re.compile(m) for m in r.get("none", [])]}
            for r in rules]


def _group_atc(group: dict, text: str) -> Tuple[str, ...]:
    """묶음의 ATC 접두어. 사용자가 한 말이 그 묶음의 문장 규칙에 맞으면(#132: "바르는 소염진통제") 규칙의 ATC로 좁힌다.
    규칙은 위에서부터 처음 맞는 것 하나만 쓴다."""
    for rule in _text_rules():
        if (rule["group"] == group["id"] and text and all(r.search(text) for r in rule["res"])
                and not any(r.search(text) for r in rule["nots"])):
            return tuple(rule["atc"])
    return tuple(group["atc"])


def _groups(symptoms: Sequence[str]) -> Optional[List[dict]]:
    names = [s for s in symptoms or [] if (s or "").strip()]
    groups = [group_of(s) for s in names]
    if not names or any(g is None for g in groups):
        return None
    return list({g["id"]: g for g in groups}.values())


def symptom_groups(symptoms: Sequence[str], text: str = "") -> Optional[List[Tuple[str, ...]]]:
    """증상들이 걸린 묶음마다 ATC 접두어 (같은 묶음은 한 번). 증상이 없거나 묶음 없는 증상이 하나라도 있으면 None."""
    groups = _groups(symptoms)
    return None if groups is None else [_group_atc(g, text) for g in groups]


def has_prefer(symptoms: Sequence[str]) -> bool:
    """증상 묶음 중 하위군 순서(prefer)가 있는 것이 있는지 (#132)."""
    return any(g.get("prefer") for g in _groups(symptoms) or [])


def subgroup_rank(atc_code: str, symptoms: Sequence[str]) -> int:
    """같은 묶음 안의 하위군 순서 (#132, 묶음의 prefer). 작을수록 앞. 제품이 든 묶음들 중 가장 앞 순위,
    prefer 목록에 없거나 prefer가 없는 묶음이면 99."""
    code = (atc_code or "").strip().upper()
    best = 99
    for g in _groups(symptoms) or []:
        if not code or not code.startswith(tuple(g["atc"])):
            continue
        for i, prefix in enumerate(g.get("prefer") or []):
            if code.startswith(prefix):
                best = min(best, i)
                break
    return best


def allowed_atc(symptoms: Sequence[str], text: str = "") -> Optional[Tuple[str, ...]]:
    """증상들에 맞는 ATC 접두어. 증상이 없거나 묶음 없는 증상이 하나라도 있으면 None (거르지 않음)."""
    groups = symptom_groups(symptoms, text)
    if groups is None:
        return None
    return tuple(dict.fromkeys(a for g in groups for a in g))


def group_cover(atc_code: str, groups: Optional[List[Tuple[str, ...]]]) -> int:
    """제품 ATC가 덮는 증상 묶음 수 (#132). 묶음이 2개 이상일 때만 센다(하나면 0): 콧물·기침·열에는
    세 묶음에 모두 드는 종합감기약(R05X)을 한 묶음뿐인 식염수 분무(R01AX)보다 앞에 둔다."""
    if not groups or len(groups) < 2:
        return 0
    code = (atc_code or "").strip().upper()
    return sum(1 for g in groups if code and code.startswith(g)) if code else 0


ATC_PATH = PATH.with_name("atc_inferred.json")


@lru_cache(maxsize=1)
def inferred_atc() -> dict:
    """ATC가 없는 제품의 추정 ATC {품목기준코드: ATC} (#121). 성분 구성이 같은 제품의 ATC로
    de/scripts/checks/build_atc_inferred.py가 만든다. 파일이 없으면 추정하지 않는다."""
    try:
        items = json.loads(ATC_PATH.read_text(encoding="utf-8"))["items"]
    except FileNotFoundError:
        return {}
    return {str(seq): str(v["atc"]) for seq, v in items.items() if v.get("atc")}


def fill_atc(item_seq: str, atc_code: str) -> Tuple[str, bool]:
    """(ATC, 추정 여부). 허가정보 ATC가 있으면 그대로, 없으면 같은 성분 제품에서 추정한 ATC, 그것도 없으면 빈 값."""
    code = (atc_code or "").strip()
    if code:
        return code, False
    guess = inferred_atc().get(str(item_seq or "").strip(), "")
    return guess, bool(guess)


def outside_group(atc_code: str, allowed: Optional[Tuple[str, ...]]) -> bool:
    """필터가 켜졌을 때 효능군에 든다고 확인되지 않은 제품은 True (#121: ATC 모름도 뺀다 — 모름은 맞다는 근거가 아니다).
    필터가 꺼져 있으면(묶음 없는 증상) False."""
    if not allowed:
        return False
    code = (atc_code or "").strip().upper()
    return not code or not code.startswith(allowed)
