from __future__ import annotations

from typing import Dict, List

from agents.core.models import Symptom

def group_symptoms_by_name(symptom_db: List[Symptom]) -> Dict[str, List[Symptom]]:
    grouped: Dict[str, List[Symptom]] = {}
    for item in symptom_db:
        key = (item.name or "").strip()
        if not key:
            continue
        grouped.setdefault(key, []).append(item)
    return grouped


def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and str(value) == "nan":
        return ""
    return str(value).strip()


def pick_canonical_symptom(group: List[Symptom]) -> Symptom | None:
    """동일 증상명이 여러 행일 때 OTC 상담용 대표 행을 고릅니다."""
    if not group:
        return None
    non_red = [s for s in group if not s.is_red_flag]
    if non_red:
        with_guide = [s for s in non_red if _as_text(s.action_guide)]
        return with_guide[0] if with_guide else non_red[0]
    return group[0]


def dedupe_symptoms_for_chat(symptom_db: List[Symptom]) -> List[Symptom]:
    """채팅/안전 검사용 증상 목록: 이름당 대표 1건만 유지."""
    grouped = group_symptoms_by_name(symptom_db)
    result: List[Symptom] = []
    for name in sorted(grouped):
        canonical = pick_canonical_symptom(grouped[name])
        if canonical:
            result.append(canonical)
    return result
