"""사용자 나이에 맞지 않는 추천 후보를 거른다 (#82). 판단 근거는 제품명과 용법 원문이다."""
from __future__ import annotations

import re
from typing import Optional

from agents.core.models import Drug

ADULT_AGE = 15   # 이 나이부터 어린이용 제품을 후보에서 뺀다. 나이를 모르면 성인으로 본다

_CHILD_NAME = re.compile(r"어린이|키즈|소아|베이비")
_NEGATED = re.compile(r"[^.]*(?:않|말\s*것|마십|마세|금지)[^.]*")   # '12세 미만은 복용하지 않습니다'는 어린이 용량이 아님
_ADULT = re.compile(
    r"성인|어른|대인|골관절염|척추염|통풍"
    r"|\d+\s*(?:세|살)\s*이상"   # 상한이 없는 'N세 이상'은 성인 포함
    r"(?!(?:에서)?\s*[~∼～\-]?\s*(?:만\s*)?\d+\s*(?:세|살)\s*(?:미만|이하))(?!(?:의)?\s*(?:소아|어린이))")
# 나이 상한이 있거나 소아 1회 용량을 적은 경우만. 주의 문구의 "소아" 언급은 세지 않는다
_CHILD_DOSE = re.compile(r"(?:세|살|개월)\s*(?:이하|미만)|(?:소아|영아|유아|어린이)[^.]{0,30}?1\s*(?:회|일)")


def is_pediatric_only(drug: Drug) -> bool:
    """제품명이 어린이용이거나, 용법에 어린이 용량만 있으면 True. 용법에 나이 안내가 없으면 False."""
    if _CHILD_NAME.search(drug.name_ko or ""):
        return True
    usage = drug.dosage or drug.label_usage
    return not _ADULT.search(usage) and bool(_CHILD_DOSE.search(_NEGATED.sub(" ", usage)))


def fits_age(drug: Drug, age: Optional[int]) -> bool:
    if age is not None and age < ADULT_AGE:
        return True
    return not is_pediatric_only(drug)
