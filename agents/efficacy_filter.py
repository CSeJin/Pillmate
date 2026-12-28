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


def allowed_atc(symptoms: Sequence[str]) -> Optional[Tuple[str, ...]]:
    """증상들에 맞는 ATC 접두어. 증상이 없거나 묶음 없는 증상이 하나라도 있으면 None (거르지 않음)."""
    names = [s for s in symptoms or [] if (s or "").strip()]
    groups = [group_of(s) for s in names]
    if not names or any(g is None for g in groups):
        return None
    return tuple(dict.fromkeys(a for g in groups for a in g["atc"]))


def outside_group(atc_code: str, allowed: Optional[Tuple[str, ...]]) -> bool:
    """효능군 밖이라고 확인된 제품만 True. ATC가 없거나 거르지 않는 경우는 False."""
    code = (atc_code or "").strip().upper()
    return bool(allowed and code) and not code.startswith(allowed)
