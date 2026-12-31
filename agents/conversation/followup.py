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
_PREGNANT_RE = re.compile(r"임신\s*(?:중|했|한|이에|이야|초기|중기|말기|\d)|임산부|임부")
# 임신 바로 뒤의 부정만 본다. "임신 중인데 괜찮지 않을까?"의 '않'은 임신 부정이 아니다
_NOT_PREGNANT_RE = re.compile(r"(?:임신|임산부|임부)(?:\s*중)?(?:은|이|는|가)?\s*(?:아니|아닌|아님|안\s*했|하지\s*않)")
# 나이 진술: "72살", "72세", "70대". "2대 맞았어", "1세대", "20살 때부터"는 나이가 아니다
_AGE_RE = re.compile(r"(?<!\d)(?:(\d{1,3})\s*(?:살|세(?!대))|([1-9]0)\s*대)(?!\s*(?:때|부터|학))")
_OTHERS_RE = re.compile(r"아이|아기|아들|딸|조카|손주|엄마|아빠|어머니|아버지|부모|할머니|할아버지|남편|아내|동생|친구")
_SELF_RE = re.compile(r"(?:^|\s)(?:저는|전|저|제가|제\s*나이|나는|난|나|내가|내\s*나이)\s")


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
    return bool(_PREGNANT_RE.search(text)) and not _NOT_PREGNANT_RE.search(text)


def apply_stated_facts(user_input, text: str) -> List[str]:
    """이번 말에서 확인한 나이·임신을 대화 상태에 저장하고, 새로 알게 된 것만 돌려준다 (#56).

    가족·친구의 나이는 저장하지 않는다(그 턴의 판정에만 쓴다). 프로필 나이는 본인을 가리키는 말일 때만 바꾼다.
    """
    facts: List[str] = []
    found = _AGE_RE.search(text)
    if found and not _OTHERS_RE.search(text):
        age = int(found.group(1) or found.group(2))
        if age != user_input.age and (user_input.age is None or _SELF_RE.search(text)):
            user_input.age = age
            facts.append(f"{age}{'대' if found.group(2) else '세'}")
    if says_pregnant(text) and "임신" not in user_input.conditions:
        user_input.conditions = [c for c in user_input.conditions if c != "없음"] + ["임신"]
        facts.append("임신")
    return facts


def rejudge_pair(last: Optional[Dict[str, Any]]) -> Optional[Tuple[List[str], str]]:
    """나이·임신만 새로 말한 턴: 직전에 확인한 약이 있으면 다시 판정한다."""
    if not last or last.get("superseded") or not last.get("target"):
        return None
    return list(last.get("current") or []), last["target"]


def not_discussed_only(names: Sequence[str], last: Optional[Dict[str, Any]], text: str) -> List[str]:
    """LLM 턴 분석이 넣은 복용약에서, 앞에서 물어보기만 한 약을 이번 말에 다시 나오지 않으면 뺀다 (#109).
    LLM은 앞 턴의 "먹어도 돼?" 약을 대화 맥락에서 복용약으로 다시 넣는다. 이번 말에 나오면 그대로 둔다 ("게보린 먹고 있어요")."""
    asked = {_squash(n) for n in [*((last or {}).get("current") or []), (last or {}).get("target") or ""] if n}
    said = _squash(text)
    return [n for n in names or [] if _squash(n) not in asked or _squash(n) in said]


def _squash(text: str) -> str:
    return "".join((text or "").split()).lower()


def banned_target(last: Optional[Dict[str, Any]]) -> Optional[str]:
    """직전 약 확인에서 금기로 답한 대상 약 (예: 7세 + 타이레놀). 다음 추천은 이 약 '대신'으로 안내한다 (#173)"""
    if not last or last.get("verdict") != "ban" or not last.get("target"):
        return None
    return last["target"]


def with_discussed_drugs(user_input, last: Optional[Dict[str, Any]]):
    """추천 안전성 검토용 입력. 앞에서 물어본 약도 먹을 수 있다고 보고 더한다. 대화 상태는 바꾸지 않는다.
    더한 약은 discussed_drug_names에도 적어, 병용금기만 거르고 성분 중복은 거르지 않게 한다 (#109)."""
    if not last or not last.get("target"):
        return user_input, []
    mine = [n for n in user_input.current_drug_names if n != "없음"]
    banned = banned_target(last)    # 금기로 답한 약은 먹지 않을 약: 성분 겹침 안내 대상이 아니다 (#173)
    added = [n for n in [*(last.get("current") or []), last["target"]] if n not in mine and n != banned]
    if not added:
        return user_input, []
    return replace(user_input, current_drug_names=mine + added, discussed_drug_names=added), added
