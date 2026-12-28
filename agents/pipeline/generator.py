from __future__ import annotations

from typing import List

from agents.core.models import SafetyResult, UserInput


def build_emergency_response(user_input: UserInput, safety_result: SafetyResult) -> str:
    lines: List[str] = []
    lines.append("[안전성 우선 안내]")
    lines.append("입력된 정보 기준으로 즉시 전문의 상담 또는 의료기관 방문이 우선될 수 있습니다.")

    if safety_result.red_flag_symptoms:
        lines.append(f"- 감지된 위험 증상: {', '.join(safety_result.red_flag_symptoms)}")

    if safety_result.general_warnings:
        lines.append("- 참고 정보:")
        for warning in safety_result.general_warnings:
            lines.append(f"  - {warning}")

    lines.append("")
    lines.append("약 추천보다 안전성 확인이 우선입니다.")
    return "\n".join(lines)
