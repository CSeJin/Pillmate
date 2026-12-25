"""LLM 답변의 복용 가능 단정 차단 (#21).

판정은 그래프가 하고 LLM은 문장만 다듬는다. LLM이 근거 없이
"함께 드셔도 괜찮아요", "안전합니다"처럼 복용 가능 여부를 단정하면
그 문장을 빼고 약사 상담 안내로 바꾸거나, 판정 초안으로 되돌린다.
"""
from __future__ import annotations

import re
from typing import List, Tuple

# 복용 가능·안전 단정. 문장 단위로 검사한다.
_TAKE = r"(복용|드시|드셔|드실|먹|섭취|사용|쓰셔|드세|병용)"
_OK = (
    r"(가능(합니다|해요|하세요|하다|하십니다)|괜찮(습니다|아요|다|으세요|을\s*거|을\s*겁)|문제\s*(가\s*)?없|상관\s*(이\s*)?없|"
    r"수\s*있(습니다|어요|다|으세요)|돼요|됩니다|되세요|된다|무방|지장\s*(이\s*)?없|무리\s*(가\s*)?없)"
)
ASSERTION_PATTERNS: List[Tuple[str, str]] = [
    # 같이/함께 + 먹어도 + 괜찮다 (사이에 말이 끼어도)
    (rf"(같이|함께|병용|동시에|겹쳐|곁들여).{{0,20}}{_TAKE}.{{0,12}}{_OK}", "병용 가능 단정"),
    (rf"{_TAKE}[가-힣]{{0,4}}도\s*.{{0,8}}{_OK}", "복용 가능 단정"),
    (r"(병용|함께|같이).{0,10}(문제|상관|지장|무리)\s*(가|는|이)?\s*없", "병용 가능 단정"),
    (r"(상호\s*작용|부작용|충돌|금기)\s*(은|이|도|는)?\s*(전혀|거의|특별히|별다른\s*)?\s*없(습니다|어요|다|으니|으므로|으세요)", "상호작용 없음 단정"),
    (r"(안전|안심)\s*(합니다|해요|하다|하십니다|하게\s*(드|복용|드실|사용))", "안전 단정"),
    (r"(걱정|염려)\s*(하지\s*않으셔도|안\s*하셔도|마세요|없으)", "안심 단정"),
    (r"(부담|걱정)\s*없이\s*(드|복용|드실|사용)", "안심 단정"),
    (r"(문제|이상)\s*(가|는)?\s*(전혀\s*)?없(습니다|어요|을\s*거|을\s*겁|을\s*것)", "문제없음 단정"),
]

# 단정이 아니라 부정·유보하는 문장 (예: "안전을 의미하지 않습니다", "괜찮을지 약사에게")
_HEDGE = re.compile(
    r"\?|(지|되지|하지)\s*않(습니다|아요|는|으며|으니|을\s*수)|아니|단정|보장|의미하지|수\s*없|모르|확인(이|이\s*)?\s*필요|확인해\s*(보|드)|"
    r"괜찮을지|괜찮은지|되는지|가능한지|없는지|여쭤|물어보|"
    r"상담\s*(후|하고|하신|하시고|해\s*보|받|을\s*받|이\s*필요)|확인\s*(후|하고|하신)|"
    r"안\s*(됩|돼|되)|못\s*(합|해)|마세요|마십시오|말\s*것|말아야|금지|피하"   # 복용하지 말라는 문장은 단정이 아님   # "약사와 상담 후 복용하는 것이 안전합니다"
)

_SPLIT = re.compile(r"(?<=[.!。~])\s+|(?<=[요다죠까])\s+(?=[가-힣A-Z0-9\"'*-])|\n+")

PHARMACIST_NOTICE = (
    "함께 드셔도 되는지는 성분 조합 확인이 필요해요. 정확한 판단은 약사와 상담해 주세요."
)


def split_sentences(text: str) -> List[str]:
    return [s.strip() for s in _SPLIT.split(text or "") if s and s.strip()]


def assertion_kind(sentence: str) -> str:
    """단정 문장이면 종류를, 아니면 빈 문자열을 돌려준다."""
    if _HEDGE.search(sentence):
        return ""
    for pattern, kind in ASSERTION_PATTERNS:
        if re.search(pattern, sentence):
            return kind
    return ""


def find_assertions(text: str) -> List[str]:
    """복용 가능 단정 문장 목록."""
    return [s for s in split_sentences(text) if assertion_kind(s)]


def strip_assertions(text: str) -> Tuple[str, List[str]]:
    """그래프 판정이 없는 LLM 답변에서 단정 문장을 빼고 약사 상담 안내를 붙인다."""
    found: List[str] = []
    out_lines: List[str] = []
    for line in (text or "").split("\n"):
        kept = []
        for s in split_sentences(line):
            if assertion_kind(s):
                found.append(s)
            else:
                kept.append(s)
        if kept or not line.strip():
            out_lines.append(" ".join(kept))
    if not found:
        return text, []
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines)).strip()
    return (f"{body}\n\n{PHARMACIST_NOTICE}" if body else PHARMACIST_NOTICE), found


def guard_polished(polished: str, draft: str) -> Tuple[str, List[str]]:
    """판정 초안을 다듬은 LLM 답변 검사. 초안에 없던 단정이 생기면 초안으로 되돌린다."""
    found = find_assertions(polished)
    if found and not find_assertions(draft):
        return draft, found
    return polished, []


# 답 없이 끝나는 말: 뒤에 이어지는 처리가 없으므로 사용자에게 보내지 않는다 (#57)
_PENDING = re.compile(
    r"(잠시|잠깐|조금)만?\s*(만\s*)?기다|기다려\s*(주|줄)|"
    r"(확인|검토|살펴|알아|조회|분석)\s*(해\s*)?(보겠|드리겠|볼게|드릴게|보도록\s*하겠|하겠습니다|할게)"
)
ASK_DRUG_NOTICE = "아직 약 확인을 하지 못했습니다. 확인할 약의 제품명이나 성분명을 알려주세요."


def strip_pending(text: str) -> Tuple[str, List[str]]:
    """대기 안내 문장을 뺀다. 남은 말에 물음이 없으면 약 이름을 되묻는다."""
    found: List[str] = []
    out_lines: List[str] = []
    for line in (text or "").split("\n"):
        kept = []
        for s in split_sentences(line):
            (found if _PENDING.search(s) else kept).append(s)
        if kept or not line.strip():
            out_lines.append(" ".join(kept))
    if not found:
        return text, []
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines)).strip()
    if not re.search(r"\?|알려\s*주|말씀해\s*주", body):
        body = f"{body}\n\n{ASK_DRUG_NOTICE}".strip()
    return body, found
