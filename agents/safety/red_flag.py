from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from agents.core.models import Symptom, UserInput
from agents.safety.emergency import detect_emergency
from agents.safety.safety import check_symptom_red_flags


@dataclass
class RedFlagCheck:
    has_red_flag: bool
    matched: List[str] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)
    action: str = ""
    level: str = "none"


def detect_red_flags(
    user_input: UserInput,
    symptom_db: List[Symptom],
    *,
    user_text: str = "",
) -> RedFlagCheck:
    """사용자 발화에 응급 징후가 있을 때만 red flag로 처리합니다."""

    combined_text = f"{user_text} {' '.join(user_input.symptoms)}".strip()
    safety_result = check_symptom_red_flags(
        user_input,
        symptom_db,
        user_text=combined_text,
    )
    matched = list(safety_result.red_flag_symptoms)
    reasons = list(safety_result.general_warnings)

    signal = detect_emergency(combined_text)
    if signal.block:
        for name, reason in zip(signal.signals, signal.reasons):
            if name not in matched:
                matched.append(name)
                reasons.append(reason)

    has_red_flag = bool(matched)
    action = "약 추천보다 의료기관/약사 상담을 우선 권고합니다." if has_red_flag else "일반 OTC 추천 흐름 진행 가능"

    return RedFlagCheck(has_red_flag=has_red_flag, matched=matched, reasons=reasons, action=action,
                        level=signal.level if has_red_flag else "none")
