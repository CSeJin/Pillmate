"""채팅 응답의 구조화 필드 (#166). 프런트는 `message`(마크다운) 대신 이 필드로 카드를 그린다.

문장은 템플릿(conversation_formatter)이 만들고, 여기서는 판정에 쓴 데이터와 템플릿 문장을 그대로 옮긴다.
형식은 docs/RESPONSE_SCHEMA.md, 고정 테스트는 tests/test_response_schema.py.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from agents.conversation.caution_text import caution_display
from agents.conversation.conversation_formatter import (
    LIMIT_NOTICE, NO_DOSAGE, _safety_unavailable, caution_notice, discussed_notice, replaced_notice, unverified_notice,
)

RECOMMENDATION_STATUS = ("recommended", "no_candidate", "safety_unavailable", "emergency")
CANDIDATE_RISK = ("low", "medium", "high")
CAUTION_CAUSES = ("current_drug", "condition", "allergy")
UNVERIFIED_SLOTS = ("current_meds", "allergies")
EMERGENCY_LEVELS = ("critical", "urgent", "caution")
EMERGENCY_SOURCES = ("router", "followup", "pipeline")


def _candidate(rank: int, item, user_input=None) -> Dict[str, Any]:
    retrieval = getattr(item, "retrieval", None)
    drug = getattr(retrieval, "drug", None)
    get = lambda obj, name, default=None: getattr(obj, name, default) or default   # noqa: E731
    risk = get(item, "risk_level", "low")
    out: Dict[str, Any] = {
        "rank": rank,
        "item_seq": get(drug, "drug_id"),
        "name": get(drug, "name_ko", ""),
        "ingredients": list(get(drug, "ingredient", [])),
        "matched_symptoms": list(get(retrieval, "matched_symptoms", [])),
        "risk_level": risk if risk in CANDIDATE_RISK else "low",
        "caution_causes": [c for c in get(item, "caution_causes", []) if c in CAUTION_CAUSES],
        "discussed_overlap": [{"drug": name, "ingredients": list(hit)} for name, hit in get(item, "discussed_overlap", [])],
    }
    if rank == 1:   # 답변(message)과 같이 1순위만 근거 문장을 싣는다. 나머지는 "다른 약은요?"로 설명
        out.update({"indications": get(drug, "indications", ""), "dosage": get(drug, "dosage", NO_DOSAGE),
                    "warnings": caution_display(drug, user_input) if drug is not None else ""})   # #173
        if out["risk_level"] in ("medium", "high"):   # 답변의 **안내** 줄과 같은 템플릿 (#120, 카드용 #168)
            out["caution_notice"] = [line.replace("**안내** ", "", 1) for line in caution_notice(item, user_input)]
    return out


def recommendation_payload(result, *, unverified: Optional[List[str]] = None,
                           discussed: Optional[List[str]] = None, rule_text: str = "",
                           replaced: Optional[str] = None) -> Dict[str, Any]:
    """증상 추천 응답 (`data_sources.recommendation`)."""
    emergency = bool(getattr(result, "is_emergency", False))
    recommended = [] if emergency else list(getattr(getattr(result, "decision", None), "recommended", None) or [])
    if emergency:
        status = "emergency"
    elif recommended:
        status = "recommended"
    elif _safety_unavailable(result):
        status = "safety_unavailable"
    else:
        status = "no_candidate"
    slots = [] if emergency else [s for s in UNVERIFIED_SLOTS if s in (unverified or [])]
    asked = [] if emergency else list(discussed or [])
    return {
        "layout": "recommendation",
        "status": status,
        "symptoms": list(getattr(getattr(result, "user_input", None), "symptoms", None) or []),
        "candidates": [_candidate(i, item, getattr(result, "user_input", None)) for i, item in enumerate(recommended, 1)],
        "limit_notice": LIMIT_NOTICE if recommended else None,                  # #85
        "unverified_slots": slots,                                               # #122
        "unverified_notice": unverified_notice(slots) or None,
        "discussed_drugs": asked,                                                # #109
        "discussed_notice": discussed_notice(asked, recommended) or None,
        "replaced_drug": None if emergency or not recommended else replaced,     # 앞에서 금기로 답한 약 (#173)
        "replaced_notice": (replaced_notice(replaced) or None) if recommended and not emergency else None,
        "rule_notice": None if emergency else (rule_text or None),
    }


def emergency_payload(*, level: Optional[str], signals: List[str], reasons: List[str],
                      actions: List[str], source: str, action: Optional[str] = None) -> Dict[str, Any]:
    """응급 판정 (`data_sources.emergency`). 약 추천은 항상 막는다."""
    return {"level": level if level in EMERGENCY_LEVELS else None, "action": action,
            "signals": list(signals or []), "reasons": list(reasons or []), "actions": list(actions or []),
            "drug_recommendation": "blocked", "source": source}
