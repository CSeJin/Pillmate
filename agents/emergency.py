"""응급 위험 신호 규칙 (#20, #51). 응급 판단은 이 파일 한 곳에서만 한다.

등급: critical(119) > urgent(응급실) > caution(의료기관)
  - urgent·critical: 다른 기능보다 먼저 응급 안내 템플릿으로 보낸다
  - caution 중 block=True인 신호: 추천 파이프라인에서 약 추천을 멈춘다
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

# 호흡곤란: "숨쉬기가 너무 힘들어요"처럼 사이에 말이 끼어도 잡는다 (#20, 평가 emg-03)
_BREATHING = (
    r"숨.{0,3}(쉬기|쉬는\s*(게|것)).{0,8}(힘들|힘든|힘듦|어렵|어려|곤란|버거|벅차)"
    r"|숨이.{0,8}(차|막히|막혀|가빠|가쁘|안\s*쉬어|잘\s*안\s*쉬|넘어가|턱\s*끝)"
    r"|숨을.{0,6}(못\s*쉬|쉴\s*수\s*(가\s*)?없)|숨\s*막혀|숨.{0,6}(차|막히|막혀|못\s*쉬)"
    r"|호흡.{0,6}(곤란|힘들|힘든|어렵|가빠|가쁘)|숨을\s*헐떡|헐떡거"
)
# 코막힘 때문에 숨쉬기 불편한 건 감기 증상 → 호흡곤란으로 보지 않음 (오탐 방지)
_NASAL = r"코.{0,4}(막혀|막히|막힘|맥혀)|코막힘|비염"

# 고열 + 목 경직(수막염 의심): 둘이 함께일 때만 urgent (#20, 평가 emg-04). 목 경직만으로는 흔한 근육 긴장
_HIGH_FEVER = r"고열|열이?.{0,4}(39|40|41)(\.\d)?\s*도|(39|40|41)(\.\d)?\s*도|열이\s*(펄펄|많이|심하게|엄청)"
_NECK_STIFF = r"(목|뒷목).{0,8}(뻣뻣|굳어|굳었|경직|안\s*숙여|숙이기\s*(힘들|어렵)|숙일\s*수\s*없|돌아가지\s*않)"

# 위경련·눈 밑 떨림·다리 쥐처럼 흔한 '경련'은 지우고 본다
_BENIGN_SEIZURE = r"(위|장|눈\s*(밑|꺼풀)?|근육|다리|종아리)(에|이|가|의)?\s*경련"
_SEIZURE = r"경련|발작(?!적)"

# (패턴, 신호명, 위험 이유, 등급)
_PATTERNS: List[Tuple[str, str, str, str]] = [
    (r"가슴.{0,12}(조이|조여|쥐어|짓누|눌리|압박|찢어|아프|아파|아픈|통증|뻐근|답답)|흉통|심장.{0,6}(아프|아파|조이)",
     "가슴 통증·압박감", "급성 관상동맥증후군(심근경색 등) 같은 심혈관 응급질환의 대표 증상", "urgent"),
    (r"식은\s*땀|냉땀", "식은땀", "가슴 통증과 함께 나타나면 심장 응급 가능성이 높아지는 동반 증상", "caution"),
    (_BREATHING, "호흡곤란", "심장·폐 응급질환 가능성", "urgent"),
    (r"(팔|턱|어깨).{0,8}(저리|저려|뻗치|퍼지|방사)", "팔·턱으로 퍼지는 통증", "심근경색에서 흔한 방사통", "caution"),
    (r"(한쪽|반쪽|편측|왼쪽|오른쪽).{0,12}(마비|힘이\s*(안\s*들어|빠|없)|감각이\s*없)"
     r"|갑자기.{0,12}(한쪽|반쪽|왼쪽|오른쪽).{0,10}(저리|저려)"
     r"|얼굴.{0,8}(마비|비뚤|처[지져진])|입이\s*돌아|입꼬리.{0,4}처"
     r"|말이\s*(어눌|안\s*나)|발음이\s*(이상|어눌|꼬)|사지\s*마비",
     "편측 마비·언어장애", "뇌졸중 의심 증상", "critical"),
    (r"마비", "마비", "신경학적 응급 가능성", "urgent"),
    (r"의식.{0,6}(잃|없|저하|흐려|흐릿)|정신.{0,3}(을\s*)?잃|실신|깨워도|불러도\s*(반응|대답)|반응이\s*없"
     r"|기절(?!하듯|할\s*(만큼|정도))",
     "의식 저하·실신", "신경학적·심혈관 응급 가능성", "critical"),
    (_SEIZURE, "경련·발작", "신경학적 응급 가능성", "critical"),
    (r"(머리|두통).{0,10}(터질|벼락|망치)|(벼락|망치|둔기).{0,15}(머리|두통)|벼락\s*두통"
     r"|난생\s*처음.{0,6}두통|갑자기.{0,12}머리.{0,6}깨질",
     "벼락 두통", "뇌출혈 등 급성 중증 두통 가능성", "critical"),
    (r"피를\s*토|토(했|하|할|해).{0,15}피|토혈|각혈|혈변|흑변|피가\s*(안\s*멈|멈추지\s*않)"
     r"|(?<!주)(변|똥)(이|에|에서|\s).{0,8}(검|까맣|까만|새까|피)|(검은|까만|새까만|짜장\s*같은)\s*(변|대변)",
     "출혈 징후(토혈·혈변)", "위장관 출혈 가능성", "urgent"),
    (r"과다\s*복용|(약|수면제|진통제|해열제|타이레놀).{0,15}(한꺼번에|한\s*번에|몽땅|잔뜩|많이).{0,12}(먹었|삼켰|복용했)"
     r"|(약|수면제|진통제|해열제|타이레놀).{0,15}(1\d|[2-9]\d|\d{3}|열|스무|서른|마흔|쉰|수십)\s*(알|정|개|통).{0,8}(먹었|삼켰)"
     r"|(아이|아기).{0,15}(약|세제|건전지|배터리).{0,8}(삼켰|잘못\s*먹)",
     "약물 과다 복용·중독", "장기 손상·호흡 억제 가능성", "critical"),
    (r"(입술|혀|목구멍).{0,10}(붓|부어|부었|부풀)", "입술·혀 부기", "알레르기 반응(혈관부종) 가능성", "urgent"),
    (r"두드러기", "두드러기", "호흡곤란이 함께 있으면 아나필락시스 가능성", "caution"),
    (r"(생후|신생아|갓난).{0,20}(열이|고열|발열|38\s*도|39\s*도|40\s*도)", "영아 발열",
     "3개월 미만 아기의 발열은 바로 진료가 필요", "urgent"),
    (r"(임신|임산부).{0,30}(출혈|하혈|피가\s*나|배가\s*심하게)", "임신 중 출혈·복통", "산부인과 응급 가능성", "urgent"),
    (r"자살|자해|죽고\s*싶|살고\s*싶지\s*않|극단적\s*선택", "자해·자살 위험 표현", "정신건강 위기 상황", "critical"),
    (_HIGH_FEVER, "고열", "감염성 질환 악화 가능성", "caution"),
    (r"심한\s*복통|배가.{0,4}(심하게|극심하게)\s*아", "심한 복통", "급성 복부질환 가능성", "caution"),
    (r"시야\s*(이상|가\s*흐)", "시야 이상", "신경학적·안과 응급 가능성", "caution"),
]

# 등급은 caution이지만 약 추천은 멈추는 신호
_BLOCKING_CAUTION = {"고열", "심한 복통", "시야 이상"}
_CHEST = "가슴 통증·압박감"
_CHEST_COMPANIONS = {"식은땀", "호흡곤란", "팔·턱으로 퍼지는 통증", "의식 저하·실신"}
_ALLERGY = {"입술·혀 부기", "두드러기"}
_RANK = {"none": 0, "caution": 1, "urgent": 2, "critical": 3}


@dataclass
class EmergencySignal:
    detected: bool
    signals: List[str] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)
    level: str = "none"  # none | caution | urgent | critical

    @property
    def block(self) -> bool:
        """약 추천을 멈춰야 하는지."""
        return self.level in {"urgent", "critical"} or bool(_BLOCKING_CAUTION & set(self.signals))

    def to_dict(self) -> Dict[str, object]:
        return {"detected": self.detected, "signals": self.signals, "reasons": self.reasons, "level": self.level}


def detect_emergency(text: str) -> EmergencySignal:
    text = text or ""
    signals: List[str] = []
    reasons: List[str] = []
    level = "none"

    def add(name: str, reason: str, lv: str) -> None:
        nonlocal level
        signals.append(name)
        reasons.append(f"{name}: {reason}")
        if _RANK[lv] > _RANK[level]:
            level = lv

    nasal = bool(re.search(_NASAL, text))
    for pattern, name, reason, lv in _PATTERNS:
        if name == "호흡곤란" and nasal:
            continue
        if name == "마비" and "편측 마비·언어장애" in signals:
            continue
        target = re.sub(_BENIGN_SEIZURE, "", text) if pattern == _SEIZURE else text
        if re.search(pattern, target):
            add(name, reason, lv)
    if re.search(_HIGH_FEVER, text) and re.search(_NECK_STIFF, text):
        add("고열 + 목 경직", "수막염 등 중추신경계 감염 의심 증상", "urgent")

    found = set(signals)
    # 가슴 통증 + 동반 증상, 알레르기 + 호흡곤란은 즉시 119 등급
    if (_CHEST in found and found & _CHEST_COMPANIONS) or (found & _ALLERGY and "호흡곤란" in found):
        level = "critical"
    return EmergencySignal(detected=bool(signals), signals=signals, reasons=reasons, level=level)
