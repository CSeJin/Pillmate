"""증상과 효능군(ATC)이 맞지 않는 추천 후보를 거른다 (#88). 판단은 data/symptom_atc.json의 표가 한다."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

PATH = Path(__file__).resolve().parents[1] / "data" / "symptom_atc.json"


@lru_cache(maxsize=1)
def load_groups() -> List[dict]:
    return [{**g, "re": re.compile(g["match"])} for g in json.loads(PATH.read_text(encoding="utf-8"))["groups"]]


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
