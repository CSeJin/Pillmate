"""기능 분기용 결정적(rule-first) 의도 라우터.

LLM 오케스트레이터보다 먼저 실행되어 다음을 보장합니다.
- 응급 위험 감지가 다른 모든 흐름보다 우선
- 복용 스케줄 / 주변 약국 / 약물 상호작용 / 특정 약 복용 가능 여부 요청은
  증상 슬롯 수집 흐름을 거치지 않고 전용 기능으로 분기
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, Iterable, List, Optional, Tuple

from agents.pipeline.drug_lexicon import lexicon_names
from agents.safety.emergency import EmergencySignal, detect_emergency


class ServiceIntent(str, Enum):
    EMERGENCY = "emergency"
    PHARMACY = "pharmacy_search"
    SCHEDULE = "medication_schedule"
    INTERACTION = "drug_interaction"
    GRAPH = "interaction_graph"
    DRUG_CHECK = "drug_check"
    NONE = "symptom_consult"


# ---------------------------------------------------------------------------
# 약물 이름 사전 (OTC 카탈로그 성분명 + 데모에 필요한 대표 전문의약품 성분)
# ---------------------------------------------------------------------------

COMMON_RX_DRUGS = (
    "와파린", "아픽사반", "리바록사반", "다비가트란", "에독사반", "클로피도그렐", "아스피린",
    "암로디핀", "로사르탄", "발사르탄", "텔미사르탄", "올메사르탄", "메트포르민", "글리메피리드",
    "시타글립틴", "다파글리플로진", "아토르바스타틴", "로수바스타틴", "심바스타틴", "레보티록신",
    "오메프라졸", "에소메프라졸", "란소프라졸", "판토프라졸", "프레드니솔론", "메토트렉세이트",
    "리튬", "디곡신", "알로퓨리놀", "탐스로신",
    "클래리트로마이신", "에리스로마이신", "플루코나졸", "이트라코나졸", "시프로플록사신", "레보플록사신", "오플록사신",
    "라사길린", "셀레길린", "에스시탈로프람", "덱스트로메토르판", "케토롤락", "아토르바스타틴",
    "이부프로펜", "덱시부프로펜", "아세트아미노펜", "타이레놀", "나프록센", "케토프로펜",
    "록소프로펜", "펠루비프로펜", "세레콕시브", "디클로페낙", "아세클로페낙",
    "세티리진", "로라타딘", "펙소페나딘", "클로르페니라민", "판토텐산", "비타민", "오메가3",
    "유산균", "철분제", "마그네슘", "칼슘", "루테인", "멜라토닌",
)

_NOT_DRUG_WORDS = {"약", "약물", "약들", "처방", "복용", "약국", "두통약", "감기약", "소화제", "진통제", "영양제"}

_lexicon_cache: Optional[List[str]] = None


def build_drug_lexicon(drugs: Iterable) -> List[str]:
    """약 이름 사전 (긴 이름 우선): Neo4j에서 export한 data/drug_lexicon.json (#22)
    + 카탈로그 제품명 괄호 안 성분명 + 대표 성분명."""
    global _lexicon_cache
    if _lexicon_cache is not None:
        return _lexicon_cache
    names = set(n for n in COMMON_RX_DRUGS if re.fullmatch(r"[가-힣A-Za-z0-9]+", n))
    names.update(lexicon_names())
    for d in drugs or []:
        for inner in re.findall(r"\(([^()]+)\)", getattr(d, "name_ko", "") or ""):
            inner = inner.strip()
            if 3 <= len(inner) <= 12 and re.fullmatch(r"[가-힣]+", inner):
                names.add(inner)
    names -= _NOT_DRUG_WORDS
    _lexicon_cache = sorted(names, key=len, reverse=True)
    return _lexicon_cache


# 사전은 함량·제형을 뗀 브랜드명이라 '타이레놀8시간이알서방정'이 '타이레놀'로 잡힌다.
# 붙여 쓴 서방·장용 제형은 이름에 남긴다: 특수 제형은 DUR 금기(소아 서방형 등)가 따로 있다 (#159)
_RELEASE_TAIL = re.compile(
    r"(?:\s(?=서방|이알|장용|지속))?[0-9A-Za-z가-힣.]{0,10}?(?:서방|이알|장용|지속|\d+시간|ER|SR|XR|CR)[0-9A-Za-z가-힣]{0,6}?"
    r"(?:필름코팅정|정|캡슐|과립|산|시럽|액)")


def find_drug_mentions(text: str, lexicon: List[str]) -> List[Tuple[str, int]]:
    """(약물명, 위치) 목록. 긴 이름이 먼저 매칭되면 그 안쪽의 짧은 이름은 무시."""
    found: List[Tuple[str, int]] = []
    taken: List[Tuple[int, int]] = []
    for name in lexicon:
        if name not in text:          # 사전이 5만 개라 정규식 전에 부분 문자열로 거른다
            continue
        for m in re.finditer(re.escape(name), text):
            s, e = m.span()
            if any(s < te and e > ts for ts, te in taken):
                continue
            tail = _RELEASE_TAIL.match(text, e)
            if tail:
                e = tail.end()
            taken.append((s, e))
            found.append((text[s:e], s))
    found.sort(key=lambda x: x[1])
    return found


def extract_age(text: str) -> Optional[int]:
    m = re.search(r"(\d{1,3})\s*대(?!\s*학)", text)
    if m:
        return int(m.group(1))
    m = re.search(r"(?:만\s*)?(\d{1,3})\s*(?:세|살)", text)
    if m:
        return int(m.group(1))
    return None


def says_no_meds(text: str) -> bool:
    return bool(re.search(r"(복용\s*중인\s*약|먹는\s*약|드시는\s*약)[^.?!]{0,20}(없|안\s*먹)", text))


def says_no_conditions(text: str) -> bool:
    return bool(re.search(r"기저\s*질환[^.?!]{0,10}없|(약이나|약과)\s*기저\s*질환[^.?!]{0,6}없", text))


_CURRENT_CUE = r"(복용\s*(하고|중|하는|해\s*오|합니다|해요)|먹고\s*있|먹는\s*중|먹고\s*있는|먹는데|먹고\s*있는데|처방\s*받아\s*먹|처방받은|먹어요|먹습니다|드시고|드시는|쓰고\s*있|쓰는데|바르고\s*있|맞고\s*있)"
_TARGET_CUE = (
    r"(먹어도|복용해도|같이\s*먹|함께\s*먹|먹으면|복용하면|될까|괜찮|드셔도|써도|사용해도|발라도|마셔도|"
    r"먹어도\s*돼|돼\s*\?|되나|되나요|돼요\?|가능해|가능한가|상관\s*없|문제\s*없)"
)


def split_current_and_target(text: str, lexicon: List[str]) -> Tuple[List[str], List[str]]:
    """'와파린을 복용하고 있습니다. 이부프로펜을 먹어도 될까요?' → (current=[와파린], target=[이부프로펜])."""
    current: List[str] = []
    target: List[str] = []
    for name, pos in find_drug_mentions(text, lexicon):
        tail = text[pos + len(name): pos + len(name) + 18]
        if re.search(_CURRENT_CUE, tail):
            bucket = current
        elif re.search(_TARGET_CUE, tail):
            bucket = target
        else:
            bucket = target
        if name not in bucket:
            bucket.append(name)
    return current, target


# ---------------------------------------------------------------------------
# 의도 분류
# ---------------------------------------------------------------------------

_GRAPH_RE = re.compile(
    r"(상호\s*작용|병용\s*금기|병용|약물\s*관계|약\s*관계).{0,12}(그래프|네트워크|관계도|시각화|그림)"
    r"|(그래프|네트워크|관계도).{0,12}(상호\s*작용|병용\s*금기|병용)"
    r"|(?:상호\s*작용|병용\s*금기|약물\s*관계)(?:을|를|이|가)?\s*(?:좀\s*)?"
    r"(?:조회|검색|확인해|확인하|찾아|보여|열어)"
)
_CURRENT_LOC_RE = re.compile(r"(현\s*위치|현재\s*위치|내\s*위치|지금\s*위치|여기|이\s*근처|가까운\s*약국|근처\s*약국|주변\s*약국)")


def is_graph_request(text: str) -> bool:
    return bool(_GRAPH_RE.search(text or ""))


def wants_current_location(text: str) -> bool:
    return bool(_CURRENT_LOC_RE.search(text or ""))


_PHARMACY_RE = re.compile(r"약국")
_PHARMACY_ACTION_RE = re.compile(r"(찾|검색|알려|어디|근처|주변|가까운|근방|위치|조회|추천)")
_SCHEDULE_RE = re.compile(r"(스케줄|스케쥴|시간표|복용\s*시간|복약\s*시간|먹는\s*시간|복용\s*일정|알람|언제\s*먹)")
_INTERACTION_RE = re.compile(
    r"(상호\s*작용|병용\s*금기|병용|"
    r"(같이|함께|동시에|겹쳐|섞어).{0,6}(먹|복용|써|쓰|사용|드셔|드시|마셔|발라|맞))"
)
_DRUG_CHECK_RE = re.compile(_TARGET_CUE)
# 약 이름이 있는 물음은 표현이 달라도 약 확인으로 보낸다 (#57). 추천 요청·이유 질문은 상담 흐름
_QUESTION_RE = re.compile(r"(\?|까요?)\s*$")   # "열이 나요"는 물음이 아니다
_NOT_CHECK_RE = re.compile(r"추천|뭐\s*(?:를\s*)?(?:먹|써)|(?:어떤|무슨|다른)\s*약|왜|말고")


@dataclass
class RouteDecision:
    intent: ServiceIntent
    reason: str
    emergency: EmergencySignal
    drug_mentions: List[str] = field(default_factory=list)
    current_mentions: List[str] = field(default_factory=list)   # 복용 중이라고 말한 약 (상태 저장용)

    def to_dict(self) -> Dict[str, object]:
        return {
            "intent": self.intent.value,
            "reason": self.reason,
            "emergency": self.emergency.to_dict(),
            "drug_mentions": self.drug_mentions,
            "current_mentions": self.current_mentions,
        }


def route_message(
    text: str,
    *,
    lexicon: List[str],
    active_service: Optional[str] = None,
) -> RouteDecision:
    """사용자 발화 → 기능 분기. active_service는 직전 턴에서 정보 수집 중이던 기능."""
    text = (text or "").strip()
    emergency = detect_emergency(text)
    mentions = [n for n, _ in find_drug_mentions(text, lexicon)]

    if emergency.detected and emergency.level in {"urgent", "critical"}:
        return RouteDecision(ServiceIntent.EMERGENCY, f"응급 위험 신호 감지: {', '.join(emergency.signals)}", emergency, mentions)

    if _PHARMACY_RE.search(text) and _PHARMACY_ACTION_RE.search(text):
        return RouteDecision(ServiceIntent.PHARMACY, "약국 + 위치/검색 표현 감지", emergency, mentions)

    if is_graph_request(text):
        return RouteDecision(ServiceIntent.GRAPH, "상호작용/병용금기 + 그래프 표현 감지 → 그래프 페이지 이동", emergency, mentions)

    if _SCHEDULE_RE.search(text):
        return RouteDecision(ServiceIntent.SCHEDULE, "복용 스케줄/시간표 표현 감지", emergency, mentions)

    if _INTERACTION_RE.search(text) and len(mentions) >= 1:
        return RouteDecision(ServiceIntent.INTERACTION, "상호작용/병용 표현 + 약물명 감지", emergency, mentions)

    if mentions and _DRUG_CHECK_RE.search(text):
        current, target = split_current_and_target(text, lexicon)
        if target:
            return RouteDecision(ServiceIntent.DRUG_CHECK, f"특정 약물({', '.join(target)}) 복용 가능 여부 질문", emergency, mentions)

    # 약 이름 2개 이상이면 표현과 무관하게 조합 판정 ("이부프로펜 메토트렉세이트", #8·평가 phr-01·03)
    if len(set(mentions)) >= 2 and active_service != ServiceIntent.SCHEDULE.value:
        return RouteDecision(ServiceIntent.INTERACTION, "약물명 2개 이상 → 조합 판정", emergency, mentions)

    if mentions and _QUESTION_RE.search(text) and not _NOT_CHECK_RE.search(text) \
            and not split_current_and_target(text, lexicon)[0]:
        return RouteDecision(ServiceIntent.DRUG_CHECK, "약 이름이 있는 물음 → 약 확인", emergency, mentions)

    # 직전 기능의 추가 정보 답변이면 해당 기능 유지
    if active_service == ServiceIntent.SCHEDULE.value and (
        mentions or re.search(r"(\d{1,2}\s*시|\d{1,2}:\d{2}|식전|식후|하루|1일|회|번|아침|점심|저녁|취침)", text)
    ):
        return RouteDecision(ServiceIntent.SCHEDULE, "복용 스케줄 추가 정보 답변", emergency, mentions)
    if active_service == ServiceIntent.PHARMACY.value and not mentions and len(text) <= 60:
        return RouteDecision(ServiceIntent.PHARMACY, "약국 검색 위치 추가 정보 답변", emergency, mentions)

    # "와파린 먹고 있어"처럼 복용약만 말한 턴: 기능 분기는 없지만 복용약은 대화 상태에 남긴다 (#7)
    if mentions:
        current, _ = split_current_and_target(text, lexicon)
        if current:
            return RouteDecision(ServiceIntent.NONE, f"복용약 진술({', '.join(current)}) → 상태 저장 후 상담 흐름",
                                 emergency, mentions, current_mentions=current)

    return RouteDecision(ServiceIntent.NONE, "기능 키워드 없음 → 증상 기반 상담 흐름", emergency, mentions)
