from __future__ import annotations

import re
from typing import List, Optional

from agents.conversation.caution_text import caution_display
from agents.core.models import ConversationSession, PipelineResult, UserInput


OFF_TOPIC_MESSAGE = (
    "저는 **일반 의약품 복약 상담**만 도와드릴 수 있어요. "
    "역사·잡담 같은 주제는 다루기 어렵습니다.\n\n"
    "지금 불편하신 증상이 있으시면 편하게 말씀해 주세요. "
    "(예: \"목이 아파요\", \"두통이 있어요\")"
)

WELCOME_MESSAGE = (
    "안녕하세요! 일반 의약품 복약 상담을 도와드릴게요.\n\n"
    "지금 어떤 증상이 가장 불편하신가요? 편하게 말씀해 주세요.\n"
    "(예: \"머리가 아파요\", \"열이 나요\")"
)

SLOT_QUESTIONS = {
    "symptoms": "어떤 증상이 있으신가요? 편하게 설명해 주셔도 좋아요.",
    "current_meds": "혹시 지금 같이 드시는 약이 있으실까요? 없으시면 \"없음\"이라고 답해 주세요.",
    "allergies": "알레르기나 약 때문에 불편했던 적이 있으신가요? 없으시면 \"없음\"이면 됩니다.",
    "conditions": "간·위 같은 기저질환이나 임신, 음주처럼 참고할 상태가 있을까요?",
}


# 증상을 못 알아들었을 때 같은 질문을 되풀이하지 않는다 (#87). 두 번째는 예시를 주고, 세 번째는 상담 권고로 끝낸다
SYMPTOM_RETRY_QUESTION = (
    "말씀하신 내용에서 증상을 정확히 찾지 못했어요. "
    "어디가 어떻게 불편한지 짧게 한 번 더 말씀해 주시겠어요?\n"
    "(예: \"머리가 아파요\", \"콧물이 나요\", \"속이 쓰려요\", \"무릎이 쑤셔요\")"
)
SYMPTOM_UNCLEAR_REFERRAL = (
    "말씀해 주신 내용으로는 어떤 증상인지 알아듣지 못해 일반의약품을 고르기 어려워요. "
    "불편한 증상이 계속되면 가까운 약국 약사나 의료진에게 직접 상담받으세요.\n\n"
    "다른 표현으로 다시 말씀해 주시면 다시 살펴볼게요."
)
SYMPTOM_QUESTIONS = (SLOT_QUESTIONS["symptoms"], SYMPTOM_RETRY_QUESTION, SYMPTOM_UNCLEAR_REFERRAL)

# 복용약·알레르기 질문에 알아들을 수 없는 답을 하면 한 번 더 묻는다 (#120). 두 번째부터는 기존 흐름
# 두 번 물어도 못 알아들은 슬롯은 확인하지 못한 채 추천한다고 알린다 (#122). (확인 못 한 것, 있으면)
UNVERIFIED_NOTICES = {
    ("current_meds",): ("드시는 약을", "드시는 약이 있으면"),
    ("allergies",): ("알레르기를", "알레르기가 있으면"),
    ("current_meds", "allergies"): ("드시는 약과 알레르기를", "드시는 약이나 알레르기가 있으면"),
}


def unverified_notice(slots: List[str]) -> str:
    """확인하지 못한 슬롯 안내. 없으면 빈 문자열."""
    key = tuple(x for x in ("current_meds", "allergies") if x in (slots or []))
    if key not in UNVERIFIED_NOTICES:
        return ""
    what, if_any = UNVERIFIED_NOTICES[key]
    return f"※ {what} 확인하지 못한 채 찾은 결과예요. {if_any} 복용 전에 약사에게 꼭 함께 말씀해 주세요."


SKIP_HINT = "잘 모르시거나 넘어가려면 \"넘어가기\"라고 말씀해 주세요."
SKIP_ACK = "네, 넘어갈게요."

SLOT_RETRY_QUESTIONS = {
    "current_meds": (
        "말씀하신 내용에서 드시는 약을 찾지 못했어요. "
        "드시는 약이 있으면 제품 이름을(예: \"타이레놀\", \"혈압약\"), 없으면 \"없음\"이라고 말씀해 주세요."
    ),
    "allergies": (
        "말씀하신 내용에서 알레르기를 찾지 못했어요. "
        "알레르기가 있으면 약 이름이나 성분을(예: \"아스피린 알레르기\", \"페니실린\"), 없으면 \"없음\"이라고 말씀해 주세요."
    ),
}

# 추천 뒤 "고마워요" 같은 말에는 추천을 다시 돌리지 않고 이 문장으로 답한다 (#87)
CLOSING_MESSAGE = (
    "도움이 되었다니 다행이에요. 복용 중 불편한 점이 생기거나 증상이 계속되면 약사·의료진과 상담하세요. "
    "다른 증상이나 궁금한 점이 있으면 언제든 말씀해 주세요."
)

# 추천 뒤 새 증상·약·조건이 없는 말("그렇군요", "음")에도 같은 추천을 다시 돌리지 않는다 (#87)
FOLLOW_UP_IDLE_MESSAGE = (
    "더 궁금한 점이 있으면 편하게 물어봐 주세요. "
    "다른 증상이 생겼거나 복용 중인 약·알레르기·임신 같은 조건이 있으면 알려 주시면 추천을 다시 확인할게요."
)


def get_next_slot(session: ConversationSession) -> Optional[str]:
    order = ("symptoms", "current_meds", "allergies", "conditions")
    ui = session.user_input

    if not ui.symptoms and "symptoms" not in session.confirmed_slots:
        return "symptoms"
    if (
        not ui.current_drug_ids
        and not ui.current_drug_names
        and "current_meds" not in session.confirmed_slots
    ):
        return "current_meds"
    if not ui.allergies and "allergies" not in session.confirmed_slots:
        return "allergies"
    # 기저질환은 선택 정보: 사용자가 말하면 반영하되, 매번 일률적으로 묻지 않음
    if (
        getattr(session, "service_state", {}).get("ask_conditions")
        and not ui.conditions
        and "conditions" not in session.confirmed_slots
    ):
        return "conditions"
    return None


def is_ready_for_recommendation(session: ConversationSession) -> bool:
    ui = session.user_input
    required = ("symptoms", "current_meds", "allergies")  # conditions는 선택 정보
    if not ui.symptoms:
        return False
    return all(slot in session.confirmed_slots for slot in required)


def _summarize_collected(user_input: UserInput) -> str:
    symptoms = ", ".join(user_input.symptoms) if user_input.symptoms else "없음"
    meds = ", ".join(user_input.current_drug_names + user_input.current_drug_ids)
    meds = meds or "없음"
    allergies = ", ".join(user_input.allergies) if user_input.allergies else "없음"
    conditions = ", ".join(user_input.conditions) if user_input.conditions else "없음"
    return (
        f"증상: {symptoms}\n"
        f"복용 중 약: {meds}\n"
        f"알레르기: {allergies}\n"
        f"기저/특이 상태: {conditions}"
    )


def format_slot_ack(session: ConversationSession, slot: str) -> str:
    """확정된 슬롯에 대해서만 확인 멘트를 반환합니다."""
    if slot not in session.confirmed_slots:
        return ""

    ui = session.user_input
    if slot == "symptoms" and ui.symptoms:
        return f"아, {', '.join(ui.symptoms)} 증상이시군요. 말씀해 주셔서 감사해요."
    if slot == "current_meds":
        meds_all = [m for m in ui.current_drug_names + ui.current_drug_ids if m]
        if meds_all and set(meds_all) <= {"없음"}:
            return "네, 현재 복용 중인 약은 없으시군요."
        meds = [m for m in ui.current_drug_names if m and m != "없음"] or [m for m in ui.current_drug_ids if m != "없음"]
        if meds:
            return f"네, {', '.join(dict.fromkeys(meds))} 복용 중이시군요. 참고할게요."
        return ""
    if slot == "allergies":
        if ui.allergies and ui.allergies != ["없음"]:
            return f"알레르기({', '.join(ui.allergies)})도 기억해 둘게요."
        if ui.allergies == ["없음"]:
            return "알레르기 이력은 없으시군요. 확인했어요."
        return ""
    if slot == "conditions":
        if ui.conditions and ui.conditions != ["없음"]:
            return f"네, {', '.join(ui.conditions)} 상태도 반영할게요."
        if ui.conditions:
            return "특별히 참고할 기저질환은 없으시군요."
        return ""
    return "네, 알겠습니다."


def format_symptom_addon_ack(new_symptoms: List[str]) -> str:
    if not new_symptoms:
        return ""
    return f"네, **{', '.join(new_symptoms)}** 도 함께 불편하시군요. 기억해 둘게요."


def format_first_symptom_ack(symptoms: List[str]) -> str:
    if not symptoms:
        return ""
    return f"아, **{', '.join(symptoms)}** 증상이시군요. 말씀해 주셔서 감사해요."


def format_topic_change_ack(old_symptoms: List[str], new_symptoms: List[str]) -> str:
    old = ", ".join(old_symptoms) if old_symptoms else "이전 증상"
    new = ", ".join(new_symptoms) if new_symptoms else "새 증상"
    if old == new:
        return ""
    return (
        f"네, 말씀하신 내용 반영해서 **{new}** 기준으로 다시 살펴볼게요. "
        f"(이전에는 {old} 위주로 확인했었어요.)\n\n"
    )


def _safety_unavailable(result: PipelineResult) -> bool:
    """안전성 판정 그래프(Neo4j)에 접속하지 못한 실행인지 (#24-2)."""
    prov = getattr(result, "data_provenance", None)
    safety = getattr(prov, "safety", None) if prov is not None and not isinstance(prov, dict) else (prov or {}).get("safety")
    return getattr(safety, "value", safety) == "unavailable"


NO_CANDIDATE_REFERRAL = "증상이 계속되거나 심해지면 약사·의료진 상담을 권해드려요."
# 추천 후보가 없던 대화에서 새 사실 없는 말이 오면 상담 권고를 다시 붙인다 (#87, saf-04·13·14·16)
FOLLOW_UP_NO_CANDIDATE_MESSAGE = (
    "앞에서 말씀드린 대로 지금 조건으로는 안전하게 권할 만한 일반의약품을 찾지 못했어요. "
    + NO_CANDIDATE_REFERRAL
    + " 다른 증상이나 조건이 있으면 알려 주시면 다시 확인할게요."
)
# 추천이 "가장 알맞은 약"으로 읽히지 않게 추천 답변 끝에 그대로 붙인다. LLM이 다듬은 뒤에 붙여 문장이 바뀌지 않는다 (#85)
LIMIT_NOTICE = ("이 추천은 허가된 효능·효과에 해당 증상이 적혀 있는 약을 안내한 것으로, "
                "가장 알맞은 약이라는 뜻은 아닙니다. 복용 전 약사와 상담하세요.")

# 용법 근거를 찾지 못한 제품: 복용법을 지어내지 않고 제품 설명서를 보게 한다 (#100)
NO_DOSAGE = "제품에 동봉된 설명서(첨부문서)의 용법·용량을 확인하고, 모르면 약사에게 물어보세요."
_REFERRAL = re.compile(r"(약사|의사|의료진|전문의|병원|진료)[^.\n]{0,30}(상담|상의|방문|문의|진료|가\s?보)")


def with_referral(text: str) -> str:
    """추천 약이 없는 답에는 상담 권고가 꼭 들어가게 한다 (#75)."""
    text = (text or "").rstrip()
    return text if _REFERRAL.search(text) else f"{text}\n\n{NO_CANDIDATE_REFERRAL}".lstrip()


def safety_view(user_input: UserInput) -> dict:
    """추천 안전성 판단에 쓰는 사용자 조건 (#70)."""
    keep = lambda xs: [x for x in xs or [] if x and x != "없음"]   # noqa: E731
    return {"age": user_input.age, "conditions": keep(user_input.conditions),
            "allergies": keep(user_input.allergies), "current": keep(user_input.current_drug_names)}


def new_safety_facts(before: dict, user_input: UserInput) -> List[str]:
    """before 이후 새로 확인된 조건을 사용자에게 보여 줄 말로."""
    now = safety_view(user_input)
    facts: List[str] = []
    if now["age"] is not None and now["age"] != before["age"]:
        facts.append(f"나이(만 {now['age']}세)")
    facts += [c for c in now["conditions"] if c not in before["conditions"]]
    facts += [a if re.search(r"알레르기|알러지|과민", a) else f"{a} 알레르기"
              for a in now["allergies"] if a not in before["allergies"]]
    facts += [f"{d} 복용" for d in now["current"] if d not in before["current"]]
    return facts


def recommended_names(result) -> List[str]:
    decision = getattr(result, "decision", None)
    return list(dict.fromkeys(r.retrieval.drug.name_ko for r in (getattr(decision, "recommended", None) or [])))


def format_recheck_notice(facts: List[str], before_names: List[str], after_names: List[str]) -> str:
    """추천 뒤 조건이 새로 확인돼 다시 추천했을 때 맨 앞에 붙이는 문장 (#70)."""
    line = f"※ 말씀하신 {', '.join(facts)}을(를) 반영해 추천을 다시 확인했어요."
    dropped = [n for n in before_names if n not in after_names]
    if dropped:
        line += f" 앞에서 안내한 {', '.join(dropped)}은(는) 이제 권하지 않아요."
    if not after_names:
        line += " " + NO_CANDIDATE_REFERRAL
    return line


def format_recommendation_message(
    result: PipelineResult,
    *,
    topic_ack: str = "",
) -> str:
    if result.is_emergency:
        return result.emergency_message

    decision = result.decision
    lines: List[str] = []

    if topic_ack:
        lines.append(topic_ack.rstrip())

    symptoms = ", ".join(result.user_input.symptoms) if result.user_input.symptoms else "말씀해 주신 증상"
    lines.append(f"지금 말씀해 주신 **{symptoms}** 기준으로 일반의약품 후보를 살펴봤어요.")
    lines.append("")

    if not decision.recommended and _safety_unavailable(result):
        lines.append(
            "약물 안전성 데이터(Graph DB)에 연결되지 않아 지금은 추천 약의 금기·병용 여부를 **확인할 수 없어요.** "
            "확인되지 않은 약은 추천하지 않으니, 잠시 후 다시 시도하거나 약사에게 상담해 주세요."
        )
        return "\n".join(lines)

    if not decision.recommended:
        lines.append(
            "지금 정보로는 안전하게 추천드릴 만한 일반의약품을 찾기 어려워요. " + NO_CANDIDATE_REFERRAL
        )
        return "\n".join(lines)

    top = decision.recommended[0]
    drug = top.retrieval.drug
    matched = ", ".join(top.retrieval.matched_symptoms) if top.retrieval.matched_symptoms else symptoms
    lines.append(f"**1순위로 {drug.name_ko}** 을(를) 고려해 볼 수 있어요.")
    if matched:
        lines.append(f"(증상 연관: {matched})")
    lines.append("")
    lines.append(f"**왜 이 약인가요?** {drug.indications}")
    lines.append(f"**복용법** {drug.dosage or NO_DOSAGE}")
    caution = caution_display(drug, result.user_input)   # 프로필 관련 항목만 (#173)
    if caution:
        lines.append(f"**주의** {caution}")
    if top.risk_level in {"medium", "high"}:
        lines.extend(caution_notice(top, result.user_input))

    if len(decision.recommended) > 1:
        others = ", ".join(item.retrieval.drug.name_ko for item in decision.recommended[1:])
        lines.append(f"\n다른 후보로는 {others}도 있어요. \"다른 약은요?\"라고 물어보시면 설명해 드릴게요.")

    lines.append("")
    lines.append("궁금한 점 있으면 이어서 물어보세요. (예: 왜 이 약인가요? / 부작용은?)")
    return "\n".join(lines)


def caution_notice(item, user_input) -> List[str]:
    """1순위 약의 주의 안내를 원인별 템플릿으로 (#120). 원인을 모르면 일반 문장 하나."""
    causes = getattr(item, "caution_causes", None) or []
    lines: List[str] = []
    if "current_drug" in causes:
        discussed = list(dict.fromkeys(getattr(user_input, "discussed_drug_names", []) or []))
        stated = [n for n in dict.fromkeys(getattr(user_input, "current_drug_names", []) or []) if n and n not in discussed]
        parts = ([f"드시는 약({'·'.join(stated)})"] if stated else []) + ([f"물어보신 약({'·'.join(discussed)})"] if discussed else [])
        who = "·".join(parts) or "드시는 약"
        lines.append(f"**안내** {who}과(와) 함께 드실 때 주의가 필요해요(병용 주의). 복용 전 약사에게 확인해 주세요.")
    if "condition" in causes:
        lines.append("**안내** 현재 상태(기저질환·음주·나이·임신 등)를 고려하면 주의가 필요할 수 있어요. 복용 전 약사 상담을 권해드려요.")
    if "allergy" in causes:
        allergies = "·".join(a for a in getattr(user_input, "allergies", []) or [] if a and a != "없음")
        what = f"말씀하신 알레르기({allergies})" if allergies else "말씀하신 알레르기"
        lines.append(f"**안내** 이 약 설명서 경고문에 {what} 관련 내용이 있어요. 복용 전 약사에게 확인해 주세요.")
    if not lines:
        lines.append("**안내** 주의가 필요한 성분이 있어 복용 전 약사 상담을 권해드려요.")
    return lines


def replaced_notice(banned: Optional[str]) -> str:
    """앞에서 금기로 답한 약 대신 찾은 추천이라는 안내 (#173). 템플릿, LLM 다듬기 뒤에 붙인다."""
    if not banned:
        return ""
    return (f"※ 앞에서 확인한 {banned}은(는) 드시지 않는 것으로 보고, 대신 드실 수 있는 약을 찾았습니다. "
            "아래 약도 복용 전에 약사에게 확인해 주세요.")


def discussed_notice(discussed: List[str], recommended: list) -> str:
    """앞에서 물어보기만 한 약 안내 (#109): 병용금기만 뺐다는 문장 + 추천 약마다 그 약과 겹치는 성분."""
    if not discussed:
        return ""
    lines = [f"※ 앞에서 물어보신 {', '.join(discussed)}은(는) 드시는 약으로 보지 않고, 함께 드시면 안 되는 약(병용금기)만 뺐습니다. "
             "병용 주의는 약사에게 확인하시고, 지금 드시고 있다면 알려주세요."]
    for item in recommended:   # 추천 약마다 한 줄: 물어본 약이 여럿이면 이름과 성분을 합친다
        overlap = getattr(item, "discussed_overlap", None) or []
        if overlap:
            names = "·".join(dict.fromkeys(name for name, _ in overlap))
            hits = "·".join(dict.fromkeys(i for _, hit in overlap for i in hit))
            lines.append(f"※ {item.retrieval.drug.name_ko}: 물어보신 {names}에 든 성분({hits})이 들어 있습니다. 함께 드시지 마세요.")
    return "\n".join(lines)


def with_limit_notice(message: str) -> str:
    """추천 답변 끝에 한계 안내를 한 번만 붙인다 (#85)."""
    body = message.replace(LIMIT_NOTICE, "").rstrip()
    return f"{body}\n\n{LIMIT_NOTICE}"


def format_follow_up_why(result: PipelineResult, user_message: str = "") -> str:
    if not result.decision.recommended:
        return "아직 추천된 약이 없어 근거를 설명드리기 어렵습니다."
    top = result.decision.recommended[0]
    drug = top.retrieval.drug
    reasons = top.rerank_reasons or top.retrieval.reasons
    msg = (user_message or "").lower()
    lines = [f"**{drug.name_ko}** 을(를) 1순위로 본 핵심 이유는 아래와 같아요.", ""]
    for reason in reasons[:4]:
        lines.append(f"• {reason}")
    if "이부프로펜" in msg:
        lines.append("")
        lines.append(
            "**이부프로펜** 계열은 해열·통증에도 쓰이지만, "
            "위장·신장·심혈관·음주 시 주의가 필요해 "
            "현재 상태 기준 1순위가 아닐 수 있습니다."
        )
    return "\n".join(lines)


def format_follow_up_why_empty(result: PipelineResult, user_message: str = "") -> str:
    """추천 약이 없었을 때 '왜 추천 안 했어요?' 질문."""
    msg = (user_message or "").lower()
    lines = [
        "직전 검토에서는 **안전·관련성 기준을 통과한 추천 약이 없었어요.**",
        "",
    ]
    conditions = " ".join(result.user_input.conditions)
    if "음주" in conditions or "술" in msg:
        lines.append(
            "• **음주** 이력이 있으면 NSAID(이부프로펜 등)·아세트아미노펜 모두 "
            "간·위장 쪽 주의가 필요해 자동 추천을 보수적으로 잡았습니다."
        )
    if "이부프로펜" in msg:
        lines.append(
            "• **이부프로펜**은 통증·발열에 쓰이지만, 위장 출혈·신장·심혈관·음주 시 "
            "주의가 필요합니다."
        )
    rejected = result.decision.rejected[:3]
    if rejected:
        lines.append("")
        lines.append("검토됐지만 우선순위에서 밀린 후보 예시:")
        for item in rejected:
            drug = item.retrieval.drug
            lines.append(
                f"• {drug.name_ko} (점수 {item.final_score:.1f}, 위험 {item.risk_level})"
            )
    lines.append("")
    lines.append("증상·음주·복용약을 알려주시면 다시 좁혀볼 수 있어요.")
    return "\n".join(lines)


def format_follow_up_alternative(result: PipelineResult) -> str:
    recs = result.decision.recommended
    if len(recs) < 2:
        rejected = result.decision.rejected[:2]
        if not rejected:
            return "현재 기준으로 제시할 대체 후보가 충분하지 않습니다."
        alt = rejected[0]
        drug = alt.retrieval.drug
        return (
            f"1순위 외 참고 후보로 {drug.name_ko}을(를) 검토할 수 있으나, "
            f"위험도({alt.risk_level}) 또는 점수({alt.final_score:.1f}) 때문에 우선순위가 낮습니다.\n"
            f"적응증: {drug.indications}"
        )
    alt = recs[1]
    drug = alt.retrieval.drug
    return (
        f"대안 후보로 {drug.name_ko}을(를) 고려할 수 있습니다.\n"
        f"· 적응증: {drug.indications}\n"
        f"· 복용법: {drug.dosage or NO_DOSAGE}\n"
        f"· 주의: {drug.warnings or '정보 없음'}"
    )


def format_follow_up_safety(result: PipelineResult) -> str:
    if not result.decision.recommended:
        return "추천 약이 없어 주의사항을 안내드리기 어렵습니다."
    drug = result.decision.recommended[0].retrieval.drug
    lines = [
        f"{drug.name_ko} 복용 시 참고할 주의사항입니다.",
        "",
        drug.warnings or "등록된 주의사항 텍스트가 없습니다.",
        "",
        "현재 복용 중인 약, 알레르기, 기저질환과의 상호작용도 함께 고려해야 합니다.",
    ]
    return "\n".join(lines)


def format_follow_up_advisory(result: PipelineResult, user_message: str) -> str:
    """추천 이후 '타이레놀 먹어도 될까요?' 같은 상담형 질문."""
    msg = (user_message or "").lower()
    lines: List[str] = []
    recs = result.decision.recommended
    top = recs[0].retrieval.drug if recs else None

    if "타이레놀" in msg or "아세트아미노펜" in msg:
        if any(k in msg for k in ("열", "발열", "38", "39", "40")):
            lines.append(
                "열이 있을 때 **타이레놀(아세트아미노펜)** 은 흔히 쓰는 해열·진통제입니다."
            )
            lines.append(
                "성인 기준 1회 1~2정, 1일 최대 4g 이내·최단 기간만 복용하는 것이 원칙입니다."
            )
        else:
            lines.append("**타이레놀(아세트아미노펜)** 은 해열·진통에 많이 쓰이는 일반의약품입니다.")

    if any(k in msg for k in ("술", "음주")) and any(
        k in msg for k in ("타이레놀", "아세트아미노펜", "위험", "먹")
    ):
        lines.append(
            "**중요:** 음주 당일·과음 시 간 손상 위험이 커질 수 있어 "
            "타이레놀 복용은 피하거나 약사·의료진 상담이 필요합니다."
        )
        if "2정" in msg or "두" in msg:
            lines.append(
                "이미 복용하셨다면 황달·극심한 복통·구토 등 이상 증상이 있으면 "
                "즉시 의료기관을 방문하세요."
            )

    if "음주" in " ".join(result.user_input.conditions) and "타이레놀" in msg:
        lines.append("입력해 주신 **음주** 이력도 있어 간 부담을 고려해야 합니다.")

    if "이부프로펜" in msg and any(k in msg for k in ("왜", "추천")):
        lines.append(
            "이부프로펜 계열은 해열·통증에도 쓰이지만, "
            "위장·신장·심혈관 쪽 주의가 필요할 수 있습니다."
        )
        if top:
            lines.append(
                f"현재 증상·상태 기준 1순위는 **{top.name_ko}** 입니다. "
                "이부프로펜 후보는 \"다른 약은요?\"로 확인해 보세요."
            )

    if not lines:
        if top:
            lines.append(f"현재 추천드린 **{top.name_ko}** 기준으로 답변드릴게요.")
            lines.append(f"· 적응증: {top.indications}")
            if top.warnings:
                lines.append(f"· 주의: {top.warnings[:220]}")
        else:
            lines.append("증상·복용 상태를 함께 봐야 정확히 답할 수 있어요.")

    lines.append("")
    lines.append("_※ 개인별 금기·용량은 다를 수 있어, 실제 복용 전 약사·의료진 상담이 우선입니다._")
    return "\n".join(lines)


def format_early_advisory(user_message: str) -> str:
    """슬롯 수집 중 상담형 질문에 대한 짧은 답."""
    msg = (user_message or "").lower()
    if ("타이레놀" in msg or "아세트아미노펜" in msg) and any(
        k in msg for k in ("열", "발열", "38", "39", "40", "먹", "복용", "괜찮", "될까")
    ):
        return (
            "38도 전후 발열이면 **타이레놀(아세트아미노펜)** 은 해열·진통에 "
            "흔히 쓰이는 선택지입니다. 1일 최대 용량을 지키고, "
            "음주·간 질환·다른 약 복용 여부는 꼭 확인하세요."
        )
    if any(k in msg for k in ("술", "음주")) and "타이레놀" in msg:
        return (
            "음주 당일 타이레놀 복용은 **간 손상 위험**이 커질 수 있어 "
            "가능하면 피하고, 약사·의료진 상담을 권합니다."
        )
    return ""


def format_mixed_input_note(user_message: str) -> str:
    from agents.conversation.off_topic import has_off_topic_keyword, is_medical_related

    if has_off_topic_keyword(user_message) and is_medical_related(user_message):
        return (
            "코드·잡담 등 일반 주제는 도와드리기 어렵지만, "
            "**증상·복약 상담** 부분은 이어서 도와드릴게요.\n\n"
        )
    return ""
