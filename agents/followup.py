"""약 확인 뒤의 후속 질문 판별과 추천 시 이어받을 약 (#55). 규칙만 쓴다."""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

# 용량·횟수를 줄여 묻거나 안전하다는 확인을 구하는 말
_FOLLOWUP_RE = re.compile(
    r"괜찮|안전|아무렇지|아무\s*(?:문제|일|이상)|문제\s*(?:없|되|될)|상관\s*없|궁합|나쁜\s*건"
    r"|한\s*두|한두|(?:한|반)\s*(?:알|번|정)|조금|소량|먹어도|먹으면|마셔도|되(?:겠|지|나)"
)
_RECOMMEND_RE = re.compile(r"추천|뭐\s*(?:를\s*)?(?:먹|써)|(?:어떤|무슨|다른)\s*약|약\s*(?:좀\s*)?(?:알려|골라|찾아)")
_FOOD_RE = re.compile(r"술|음주|맥주|소주|커피|자몽|우유")
_PREGNANT_RE = re.compile(r"임신\s*(?:중|했|한|\d)|임산부|임부")
_NOT_RE = re.compile(r"아니|아닌|않")


def followup_pair(text: str, mentions: Sequence[str], last: Optional[Dict[str, Any]]
                  ) -> Optional[Tuple[List[str], str]]:
    """직전 약 확인에 이어지는 질문이면 (상대 약, 대상 약). 새 약이나 추천 요청이면 None."""
    if not last or last.get("superseded") or not last.get("target"):
        return None
    current = list(last.get("current") or [])
    pair = {last["target"], *current}
    if not set(mentions) <= pair or _RECOMMEND_RE.search(text) or not _FOLLOWUP_RE.search(text):
        return None
    return current, last["target"]


def followup_unrecognized(text: str, last: Dict[str, Any]) -> List[str]:
    """직전에 못 알아들은 약 + 이번에 새로 묻는 음식·음료 (데이터가 없어 'OK'를 쓸 수 없다)."""
    return list(dict.fromkeys([*(last.get("unrecognized") or []), *_FOOD_RE.findall(text)]))


def says_pregnant(text: str) -> bool:
    return bool(_PREGNANT_RE.search(text)) and not _NOT_RE.search(text)


def with_discussed_drugs(user_input, last: Optional[Dict[str, Any]]):
    """추천 안전성 검토용 입력. 앞에서 물어본 약도 먹을 수 있다고 보고 더한다. 대화 상태는 바꾸지 않는다."""
    if not last or not last.get("target"):
        return user_input, []
    mine = [n for n in user_input.current_drug_names if n != "없음"]
    added = [n for n in [*(last.get("current") or []), last["target"]] if n not in mine]
    if not added:
        return user_input, []
    return replace(user_input, current_drug_names=mine + added), added
