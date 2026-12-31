"""Multi-turn Conversational Agentic RAG 오케스트레이터."""

from __future__ import annotations

from dataclasses import replace
from typing import List, Optional

from agents.core.agent_trace import AgentStep, format_agent_trace, format_turn_reasoning_lines
from agents.core.config import AppConfig, load_config
from agents.conversation.conversation_formatter import (
    OFF_TOPIC_MESSAGE,
    WELCOME_MESSAGE,
    SLOT_QUESTIONS,
    SLOT_RETRY_QUESTIONS,
    SKIP_ACK,
    SKIP_HINT,
    CLOSING_MESSAGE,
    FOLLOW_UP_IDLE_MESSAGE,
    FOLLOW_UP_NO_CANDIDATE_MESSAGE,
    SYMPTOM_QUESTIONS,
    format_early_advisory,
    format_first_symptom_ack,
    format_follow_up_advisory,
    format_follow_up_alternative,
    format_follow_up_safety,
    format_follow_up_why,
    format_follow_up_why_empty,
    format_mixed_input_note,
    format_recheck_notice,
    with_limit_notice,
    discussed_notice,
    replaced_notice,
    unverified_notice,
    format_recommendation_message,
    new_safety_facts,
    recommended_names,
    safety_view,
    with_referral,
    format_slot_ack,
    format_symptom_addon_ack,
    format_topic_change_ack,
    get_next_slot,
    is_ready_for_recommendation,
)
from agents.core.trace_sink import NullTraceSink, TraceSink
from agents.conversation.off_topic import has_off_topic_keyword, is_medical_related
from agents.conversation.slot_extractor import SlotExtractionResult, canonical_symptom
from agents.conversation.hangul_keyboard import is_latin
from agents.conversation.slot_extractor import is_filler_answer, is_skip_answer
from agents.llm.llm_client import begin_turn, extract_symptoms_llm, is_llm_enabled, note_guard, polish_response_llm, turn_summary
from agents.safety.assertion_guard import guard_polished, strip_assertions, strip_pending
from agents.llm.llm_orchestrator import (
    TurnPlan,
    generate_rag_reply_llm,
    orchestrate_turn_llm,
)
from agents.core.models import UserInput
from agents.pipeline.enhanced_pipeline import run_enhanced_pipeline_core
from agents.integrations.types import provenance_to_dict
from agents.conversation.response_payload import emergency_payload, recommendation_payload
from agents.conversation.intent_detector import UserIntent, detect_intent
from agents.core.models import (
    ConversationPhase,
    ConversationResponse,
    ConversationSession,
    ConversationTurn,
    Drug,
    PipelineResult,
    Symptom,
)
from agents.conversation.slot_extractor import (
    extract_slots_from_message,
    merge_user_input,
    pick_primary_symptoms,
    replace_primary_symptoms,
)
from agents.conversation.symptom_utils import dedupe_symptoms_for_chat
from agents.safety.emergency import EmergencySignal
from agents.pipeline.drug_lexicon import korean_names
from agents.pipeline.drug_typo import correct_typos
from agents.conversation.followup import apply_stated_facts, banned_target, followup_pair, not_discussed_only, rejudge_pair, with_discussed_drugs
from agents.conversation.service_router import (
    COMMON_RX_DRUGS, RouteDecision, ServiceIntent, build_drug_lexicon, extract_age, route_message,
)
from agents.safety.safety_rules import apply_stated_risks, rule_notice
from agents.conversation.service_agents import (
    add_typo_notice,
    handle_drug_check,
    handle_drug_followup,
    handle_emergency,
    handle_emergency_followup,
    handle_graph,
    handle_pharmacy,
    handle_schedule,
    make_graph_pair_checker,
)
import os

# 같은 슬롯 질문이 이 횟수 이상 반복되면 확보된 정보로 진행 (무한 질문 루프 방지)
MAX_CLARIFY_TURNS = 3


_PLAIN_ANSWER_SLOTS = {"current_meds", "allergies", "conditions"}


def _use_llm_orchestrator() -> bool:
    if not is_llm_enabled():
        return False
    return os.getenv("USE_LLM_ORCHESTRATOR", "true").lower() in {"1", "true", "yes"}


class ConversationalAgent:
    """대화형 Agentic RAG 에이전트."""

    def __init__(
        self,
        drugs: List[Drug],
        symptoms: List[Symptom],
        config: Optional[AppConfig] = None,
        trace_sink: Optional[TraceSink] = None,
    ):
        self.drugs = drugs
        self.symptoms = symptoms
        self.symptoms_for_safety = dedupe_symptoms_for_chat(symptoms)
        self.config = config or load_config()
        self.trace_sink: TraceSink = trace_sink or NullTraceSink()
        self._last_pipeline_result: Optional[PipelineResult] = None
        self._recheck: Optional[dict] = None

    def create_session(self) -> ConversationSession:
        return ConversationSession()

    def start_session(self) -> ConversationResponse:
        session = self.create_session()
        session.phase = ConversationPhase.COLLECTING
        session.turns.append(ConversationTurn(role="assistant", content=WELCOME_MESSAGE))
        return ConversationResponse(
            message=WELCOME_MESSAGE,
            session=session,
            phase=session.phase,
        )

    def _mark_slots_confirmed(self, session: ConversationSession, slot: Optional[str]) -> None:
        if not slot:
            return
        session.confirmed_slots.add(slot)
        session.pending_slot = None

    def _slot_was_answered(
        self,
        slot: str,
        extraction: SlotExtractionResult,
        message: str,
    ) -> bool:
        text = (message or "").strip()
        negative = extraction.is_negative_answer

        if slot == "symptoms":
            return bool(extraction.extracted_symptoms)
        if slot == "current_meds":
            return bool(extraction.extracted_drugs) or bool(
                extraction.user_input.current_drug_names
            ) or (negative and len(text.replace(" ", "")) <= 15)
        if slot == "allergies":
            return bool(extraction.extracted_allergies)
        if slot == "conditions":
            return bool(extraction.extracted_conditions)
        return False

    def _stream_turn_trace(self, intent: UserIntent, session: ConversationSession, notes: List[str]) -> None:
        if not self.config.show_reasoning:
            return
        self.trace_sink.begin()
        for line in format_turn_reasoning_lines(
            intent=intent.value,
            phase=session.phase.value,
            notes=notes,
        ):
            self.trace_sink.step(line)

    def _stream_pipeline_step(self, step: AgentStep) -> None:
        if not self.config.show_reasoning:
            return
        from agents.core.agent_trace import format_step_line

        self.trace_sink.begin()
        for line in format_step_line(step).splitlines():
            self.trace_sink.step(line)

    def _respond(
        self,
        session: ConversationSession,
        message: str,
        *,
        debug_trace: Optional[str] = None,
        data_sources: Optional[dict] = None,
        reasoning_trace: Optional[dict] = None,
    ) -> ConversationResponse:
        session.turns.append(ConversationTurn(role="assistant", content=message))
        trace = debug_trace
        sources = data_sources
        rtrace = reasoning_trace
        if self._last_pipeline_result:
            if self.config.enable_agent_trace:
                trace = format_agent_trace(self._last_pipeline_result.trace_steps)
            if sources is None and self._last_pipeline_result.data_provenance is not None:
                sources = provenance_to_dict(self._last_pipeline_result.data_provenance)
            # 이전 파이프라인의 Trace를 이번 턴의 실행 기록처럼 재사용하지 않음 (미실행 단계 노출 방지)
        self.trace_sink.end()
        return ConversationResponse(
            message=message,
            session=session,
            phase=session.phase,
            debug_trace=trace if self.config.enable_agent_trace else None,
            data_sources=sources,
            reasoning_trace=rtrace if self.config.enable_reasoning_trace else None,
        )

    def _apply_extraction(self, session: ConversationSession, message: str) -> SlotExtractionResult:
        pending = session.pending_slot
        extraction = extract_slots_from_message(
            message,
            self.drugs,
            self.symptoms,
            pending_slot=pending,
        )
        session.user_input = merge_user_input(session.user_input, extraction.user_input)

        if pending:
            if self._slot_was_answered(pending, extraction, message):
                self._mark_slots_confirmed(session, pending)
            elif extraction.extracted_symptoms:
                session.confirmed_slots.add("symptoms")
        elif extraction.extracted_symptoms:
            session.confirmed_slots.add("symptoms")
        elif extraction.extracted_drugs:
            session.confirmed_slots.add("current_meds")
        elif extraction.extracted_allergies:
            session.confirmed_slots.add("allergies")
        elif extraction.extracted_conditions:
            session.confirmed_slots.add("conditions")

        ui = session.user_input
        if ui.symptoms:
            session.confirmed_slots.add("symptoms")
            session.service_state.pop("symptom_miss", None)
        if ui.current_drug_ids or ui.current_drug_names:
            session.confirmed_slots.add("current_meds")
        if ui.allergies:
            session.confirmed_slots.add("allergies")
        if ui.conditions:
            session.confirmed_slots.add("conditions")

        return extraction

    def _has_new_facts(self, text: str) -> bool:
        """추천을 다시 돌릴 거리(증상·약·알레르기·조건)가 이번 말에 있는지 (#87)."""
        ex = extract_slots_from_message(text, self.drugs, self.symptoms)
        return bool(ex.extracted_symptoms or ex.extracted_drugs or ex.extracted_allergies
                    or ex.extracted_conditions)

    def _ask_symptoms(self, session: ConversationSession) -> str:
        """증상을 못 알아들은 횟수에 따라 묻는 말을 바꾼다. 세 번째는 상담 권고로 끝내고 처음부터 다시 받는다 (#87)."""
        st = session.service_state
        miss = int(st.get("symptom_miss", 0))
        last = len(SYMPTOM_QUESTIONS) - 1
        st["symptom_miss"] = 0 if miss >= last else miss + 1
        session.pending_slot = "symptoms"
        session.phase = ConversationPhase.CLARIFYING
        return SYMPTOM_QUESTIONS[min(miss, last)]

    def _slot_retry(self, session: ConversationSession, slot: Optional[str],
                    extraction: SlotExtractionResult, text: str) -> str:
        """복용약·알레르기 질문에 아무것도 알아듣지 못한 답이면 다시 묻는다 (#120).
        넘어가겠다고 할 때까지 계속 묻고, 두 번째부터 넘어가는 방법을 알려 준다 (#122)."""
        st = session.service_state
        if slot not in SLOT_RETRY_QUESTIONS or slot in session.confirmed_slots:
            st.pop("slot_miss", None)
            return ""
        if (extraction.extracted_symptoms or extraction.extracted_drugs or extraction.extracted_allergies
                or extraction.extracted_conditions or extraction.is_negative_answer):
            st.pop("slot_miss", None)
            return ""
        miss = st.get("slot_miss") or {}
        count = miss.get("count", 0) + 1 if miss.get("slot") == slot else 1
        st["slot_miss"] = {"slot": slot, "count": count}
        session.pending_slot = slot
        session.phase = ConversationPhase.CLARIFYING
        return SLOT_RETRY_QUESTIONS[slot] if count == 1 else f"{SLOT_RETRY_QUESTIONS[slot]} {SKIP_HINT}"

    def _is_skip_turn(self, session: ConversationSession, text: str) -> bool:
        """복용약·알레르기를 기다리는 중에 넘어가겠다는 말 (#122)."""
        return (session.pending_slot in SLOT_RETRY_QUESTIONS and session.pending_slot not in session.confirmed_slots
                and session.phase in {ConversationPhase.COLLECTING, ConversationPhase.CLARIFYING}
                and is_skip_answer(text))

    def _skip_slot(self, session: ConversationSession, text: str) -> ConversationResponse:
        """그 슬롯을 확인하지 못한 것으로 적고 다음으로 간다. 추천에는 확인 못 했다는 안내가 붙는다 (#122)."""
        slot = session.pending_slot
        st = session.service_state
        st.pop("slot_miss", None)
        unverified = st.setdefault("unverified_slots", [])
        if slot not in unverified:
            unverified.append(slot)
        session.confirmed_slots.add(slot)
        session.pending_slot = None
        if is_ready_for_recommendation(session):
            return self._run_recommendation(session, topic_ack="")
        return self._respond(session, f"{SKIP_ACK}\n\n{self._ask_next_slot(session)}")

    def _unverified_slots(self, session: ConversationSession) -> List[str]:
        """두 번 못 알아들었고 그 뒤에도 값을 받지 못한 슬롯 (#122). 나중에 말해 준 것은 뺀다."""
        ui = session.user_input
        known = {"current_meds": bool(ui.current_drug_ids or ui.current_drug_names), "allergies": bool(ui.allergies)}
        slots = [s for s in session.service_state.get("unverified_slots", []) if not known.get(s)]
        session.service_state["unverified_slots"] = slots
        return slots

    def _ask_next_slot(self, session: ConversationSession) -> str:
        slot = get_next_slot(session)
        if slot == "symptoms":
            return self._ask_symptoms(session)
        session.pending_slot = slot
        session.phase = ConversationPhase.CLARIFYING
        if slot:
            return SLOT_QUESTIONS[slot]
        return (
            "필요한 정보를 모두 확인했습니다. "
            "지금 일반의약품 후보를 검토해 드릴까요? (예: \"추천해 주세요\")"
        )

    def _latest_user_text(self, session: ConversationSession) -> str:
        for turn in reversed(session.turns):
            if turn.role == "user" and turn.content.strip():
                return turn.content.strip()
        return ""

    def _sync_confirmed_slots(self, session: ConversationSession) -> None:
        ui = session.user_input
        if ui.symptoms:
            session.confirmed_slots.add("symptoms")
        if ui.current_drug_ids or ui.current_drug_names:
            session.confirmed_slots.add("current_meds")
        if ui.allergies:
            session.confirmed_slots.add("allergies")
        if ui.conditions:
            session.confirmed_slots.add("conditions")

    def _apply_turn_plan(self, session: ConversationSession, plan: TurnPlan, text: str = "") -> None:
        names = [x.name for x in self.symptoms if x.name]
        context = " ".join(t.content for t in session.turns if t.role == "user")
        symptoms = list(dict.fromkeys(canonical_symptom(x, names, context) for x in (plan.symptoms or [])))
        patch = UserInput(symptoms=symptoms)
        drugs = not_discussed_only(plan.current_drug_names, session.service_state.get("last_drug_check"), text)
        if drugs:
            patch.current_drug_names = drugs
        if plan.allergies:
            patch.allergies = plan.allergies
        if plan.conditions:
            patch.conditions = plan.conditions
        session.user_input = merge_user_input(session.user_input, patch)
        for slot in plan.slots_answered:
            session.confirmed_slots.add(slot)
        self._sync_confirmed_slots(session)
        session.pending_slot = get_next_slot(session)

    def _polish_message(self, draft: str, user_message: str, session: Optional[ConversationSession] = None, result: Optional[PipelineResult] = None) -> str:
        if result and session and _use_llm_orchestrator():
            refined = generate_rag_reply_llm(user_message, session, result, draft)
            if refined:
                return self._guard_polished(refined, draft, "rag_reply")
        if is_llm_enabled():
            polished = polish_response_llm(draft, user_message)
            return self._guard_polished(polished, draft, "polish") if polished else draft
        return draft

    @staticmethod
    def _guard_polished(text: str, draft: str, purpose: str) -> str:
        """판정 초안에 없던 복용 가능 단정이 생기면 초안으로 되돌린다 (#21)."""
        text, found = guard_polished(text, draft)
        if not found and strip_pending(text)[1]:     # 다듬은 답이 대기 안내를 넣으면 초안 (#57)
            text, found = draft, strip_pending(text)[1]
        if found:
            note_guard(purpose, found)
        return text

    @staticmethod
    def _guard_plan_reply(reply: str) -> str:
        """그래프 판정 없이 LLM이 쓴 답변에서 단정 문장을 뺀다 (#21)."""
        text, found = strip_assertions(reply)
        text, pending = strip_pending(text)          # "확인해 보겠습니다"로 끝나는 답 차단 (#57)
        found = found + pending
        if found:
            note_guard("orchestrate_turn", found)
        return text

    def _is_plain_slot_answer(self, session: ConversationSession, text: str) -> bool:
        """대기 중인 슬롯에 "없어요"처럼 부정으로만 답한 턴. 규칙 슬롯 흐름이 처리해 LLM을 부르지 않는다 (#89).
        넘어가겠다는 말도 규칙 흐름이 받는다 (#122)."""
        if self._is_skip_turn(session, text):
            return True
        if session.pending_slot not in _PLAIN_ANSWER_SLOTS:
            return False
        if session.phase not in {ConversationPhase.COLLECTING, ConversationPhase.CLARIFYING}:
            return False
        ex = extract_slots_from_message(text, self.drugs, self.symptoms, pending_slot=session.pending_slot)
        if not ex.is_negative_answer or ex.extracted_symptoms or ex.extracted_drugs:
            return False
        return set(ex.extracted_allergies) <= {"없음"} and set(ex.extracted_conditions) <= {"없음"}

    def _is_unparsed_slot_answer(self, session: ConversationSession, text: str) -> bool:
        """복용약·알레르기 질문에 규칙이 아무것도 찾지 못한 답 (#122). LLM 모드도 규칙 흐름의 재질문·안내를 탄다."""
        if session.pending_slot not in SLOT_RETRY_QUESTIONS or session.pending_slot in session.confirmed_slots:
            return False
        if session.phase not in {ConversationPhase.COLLECTING, ConversationPhase.CLARIFYING}:
            return False
        ex = extract_slots_from_message(text, self.drugs, self.symptoms, pending_slot=session.pending_slot)
        return not (ex.extracted_symptoms or ex.extracted_drugs or ex.extracted_allergies
                    or ex.extracted_conditions or ex.is_negative_answer)

    @staticmethod
    def _plan_answers_slot(plan, slot: Optional[str]) -> bool:
        """LLM 턴 분석이 대기 중인 슬롯에 '없음'이 아닌 값을 찾았거나 증상·조건·응급을 찾았는지 (#122).
        못 알아들은 답에 LLM이 '없음'을 채워 알레르기를 모르는 채 추천하던 것을 막는다."""
        values = {"current_meds": plan.current_drug_names, "allergies": plan.allergies}.get(slot or "", [])
        real = [v for v in values if (v or "").strip() and v.strip() not in {"없음", "없어요", "모름"}]
        return bool(real or plan.symptoms or plan.conditions or plan.is_emergency)

    @staticmethod
    def _plan_has_new_facts(session: ConversationSession, plan) -> bool:
        """LLM 턴 분석이 지금 세션에 없는 증상·약·알레르기·조건을 찾았는지 (#129). '없음'은 새 정보가 아니다."""
        ui = session.user_input
        known = {"symptoms": ui.symptoms, "current_drug_names": ui.current_drug_names,
                 "allergies": ui.allergies, "conditions": ui.conditions}
        for name, have in known.items():
            new = {(v or "").strip() for v in getattr(plan, name) or []} - {"", "없음", "없어요", "모름"}
            if new - {(v or "").strip() for v in have or []}:
                return True
        return False

    def _asks_recommendation(self, session: ConversationSession, text: str) -> bool:
        """추천을 다시 해 달라거나 증상이 바뀌었다는 말 (규칙 의도). 이때는 새 정보가 없어도 다시 추천한다."""
        intent = detect_intent(text, has_recommendation=True, pending_slot=session.pending_slot)
        return intent in {UserIntent.SYMPTOM_CHANGE, UserIntent.REQUEST_RECOMMENDATION}

    def _process_message_llm(
        self,
        session: ConversationSession,
        text: str,
    ) -> Optional[ConversationResponse]:
        unparsed = self._is_unparsed_slot_answer(session, text)
        if unparsed and is_latin(text):   # 영문 자판 그대로 친 말(qwer)은 LLM에 묻지 않는다 (#122)
            return None
        if self._last_pipeline_result and is_latin(text) and not self._has_new_facts(text):
            return None   # 추천 뒤 알아볼 수 없는 영문 입력: 규칙 흐름의 안내 문장 (#129, LLM이 "이해할 수 없습니다"라고 지어내지 않게)
        plan = orchestrate_turn_llm(
            text,
            session,
            has_recommendation=self._last_pipeline_result is not None
            and session.phase
            in {
                ConversationPhase.FOLLOW_UP,
                ConversationPhase.RECOMMENDING,
                ConversationPhase.EMERGENCY,
            },
        )
        if not plan:
            return None
        if unparsed and not self._plan_answers_slot(plan, session.pending_slot):
            return None   # 규칙 흐름: 한 번 다시 묻고, 그래도 모르면 확인 못 했다는 안내와 함께 추천 (#120·#122)

        notes = [plan.reasoning] if plan.reasoning else ["LLM 턴 분석"]
        self._stream_turn_trace(UserIntent.PROVIDE_INFO, session, notes)

        if text.lower() in {"quit", "exit", "종료", "끝", "bye", "나가기"}:
            session.phase = ConversationPhase.ENDED
            return self._respond(session, "상담을 종료합니다. 증상이 지속되면 의료진 상담을 권장합니다.")

        if any(k in text for k in ("처음부터", "다시 시작", "리셋", "reset")):
            new_session = self.create_session()
            new_session.phase = ConversationPhase.COLLECTING
            self._last_pipeline_result = None
            msg = WELCOME_MESSAGE + "\n\n(대화를 새로 시작합니다.)"
            new_session.turns.append(ConversationTurn(role="assistant", content=msg))
            return ConversationResponse(message=msg, session=new_session, phase=new_session.phase)

        if plan.is_off_topic and not (plan.symptoms or plan.current_drug_names or plan.conditions):
            msg = self._guard_plan_reply(plan.reply) if plan.reply else OFF_TOPIC_MESSAGE
            return self._respond(session, msg)

        prior_symptoms = list(session.user_input.symptoms)
        rerun_without_facts = bool(self._last_pipeline_result) and plan.run_recommendation \
            and not self._plan_has_new_facts(session, plan) and not self._has_new_facts(text) \
            and not self._asks_recommendation(session, text)
        self._apply_turn_plan(session, plan, text)

        # 규칙이 놓쳐도 LLM이 응급으로 보면 추천하지 않는다. LLM은 응급을 추가할 수만 있다 (#51)
        if plan.is_emergency:
            return self._llm_emergency(session, text)

        if rerun_without_facts:   # 추천 뒤 새 정보 없는 말에 같은 추천을 다시 내지 않는다 (#129, rules는 #87)
            self._stream_turn_trace(UserIntent.UNKNOWN, session, ["새 증상·약·조건 없음: 추천을 다시 실행하지 않음"])
            session.phase = ConversationPhase.FOLLOW_UP
            return self._respond(session, FOLLOW_UP_IDLE_MESSAGE if recommended_names(self._last_pipeline_result)
                                 else FOLLOW_UP_NO_CANDIDATE_MESSAGE)

        if self._last_pipeline_result and not plan.run_recommendation:
            if plan.reply:
                session.phase = ConversationPhase.FOLLOW_UP
                reply = self._guard_plan_reply(plan.reply)
                if not self._last_pipeline_result.decision.recommended:   # 추천이 없던 대화의 후속 답 (#75)
                    reply = with_referral(reply)
                return self._respond(session, reply)

        if plan.run_recommendation and session.user_input.symptoms:
            return self._run_recommendation(session, user_text=text)

        if is_ready_for_recommendation(session):
            return self._run_recommendation(session)

        if self._clarify_limit_reached(session):
            return self._run_recommendation(session, user_text=text)

        next_slot = get_next_slot(session)
        if next_slot in SLOT_QUESTIONS and next_slot != "symptoms":
            # 기다리는 항목은 템플릿 질문으로 묻는다 (#129: LLM이 "나이와 성별"을 묻는데 "없어요"가 복용약 답이 됨)
            ack = format_first_symptom_ack(session.user_input.symptoms) \
                if session.user_input.symptoms and not prior_symptoms else ""
            session.pending_slot = next_slot
            session.phase = ConversationPhase.CLARIFYING
            return self._respond(session, (ack + "\n\n" if ack else "") + SLOT_QUESTIONS[next_slot])
        msg = self._guard_plan_reply(plan.reply) if plan.reply else ""
        if not msg:
            msg = SLOT_QUESTIONS.get(next_slot or "symptoms", WELCOME_MESSAGE)
        session.phase = ConversationPhase.CLARIFYING
        return self._respond(session, msg)

    def _llm_emergency(self, session: ConversationSession, text: str) -> ConversationResponse:
        signal = EmergencySignal(
            detected=True, signals=["응급 의심 증상"],
            reasons=["응급 의심 증상: 말씀하신 내용에 지체하면 위험할 수 있는 상황이 있습니다"], level="urgent",
        )
        route = RouteDecision(ServiceIntent.EMERGENCY, "LLM 턴 분석에서 응급 의심", signal, [])
        return self._apply_service_result(session, handle_emergency(text, route, session.user_input))

    def _resolve_symptoms_from_message(self, message: str) -> List[str]:
        extraction = extract_slots_from_message(
            message,
            self.drugs,
            self.symptoms,
            pending_slot=None,
        )
        if extraction.extracted_symptoms:
            return extraction.extracted_symptoms

        if is_llm_enabled():
            known = sorted({s.name for s in self.symptoms if s.name})
            llm_symptoms = extract_symptoms_llm(message, known)
            if llm_symptoms:
                return pick_primary_symptoms(llm_symptoms, message)
        return []

    def _run_recommendation(
        self,
        session: ConversationSession,
        *,
        topic_ack: str = "",
        user_text: str = "",
    ) -> ConversationResponse:
        session.phase = ConversationPhase.RECOMMENDING
        session.service_state["clarify_count"] = 0
        context = user_text or self._latest_user_text(session)
        if self.config.show_reasoning:
            self.trace_sink.begin()
        last = session.service_state.get("last_drug_check")
        review_input, discussed = with_discussed_drugs(session.user_input, last)   # 앞서 물어본 약 (#55)
        banned = None if (last or {}).get("superseded") else banned_target(last)   # 금기로 답한 약 (#173)
        said = " ".join(t.content.strip() for t in session.turns
                        if t.role == "user" and t.content.strip() and not is_filler_answer(t.content))
        review_input = replace(review_input, request_text=said)   # 슬롯 답 턴에도 앞서 한 요구를 본다 (#132)
        if last:
            session.service_state["last_drug_check"] = {**last, "superseded": True}
        result = run_enhanced_pipeline_core(
            review_input,
            self.drugs,
            self.symptoms_for_safety,
            top_k=self.config.top_k,
            config=self.config,
            context_text=context,
            on_step=self._stream_pipeline_step if self.config.show_reasoning else None,
        )
        self._last_pipeline_result = result

        unverified: List[str] = []
        if result.is_emergency:
            session.phase = ConversationPhase.EMERGENCY
            message = result.emergency_message
        else:
            session.phase = ConversationPhase.FOLLOW_UP
            draft = format_recommendation_message(result, topic_ack=topic_ack)
            # 추천 약이 없으면 템플릿 그대로 쓴다: LLM이 상담 권고를 빼거나 추천이 있는 것처럼 바꾸지 않게 (#75)
            message = draft if not result.decision.recommended else self._polish_message(
                draft,
                user_text or context,
                session=session,
                result=result,
            )
            if result.decision.recommended:
                message = with_limit_notice(message)   # 다듬은 뒤에 붙여 문장을 고정 (#85)
            if discussed:   # 병용금기만 거르고 성분 중복은 뒤로 보내 안내 (#109)
                message = f"{discussed_notice(discussed, result.decision.recommended)}\n\n{message}"
            if banned and result.decision.recommended:
                message = f"{replaced_notice(banned)}\n\n{message}"
            if rule_notice(review_input):
                message = f"{rule_notice(review_input)}\n\n{message}"
            unverified = self._unverified_slots(session)
            if unverified:   # 복용약·알레르기를 두 번 못 알아들은 채 추천 (#122)
                message = f"{unverified_notice(unverified)}\n\n{message}"
            session.last_pipeline_summary = message

        debug_trace = (
            format_agent_trace(result.trace_steps)
            if self.config.enable_agent_trace
            else None
        )
        data_sources = dict(provenance_to_dict(result.data_provenance) or {})
        data_sources["recommendation"] = recommendation_payload(   # 구조화 필드 (#166)
            result, unverified=unverified, discussed=discussed, rule_text=rule_notice(review_input),
            replaced=banned)
        if result.is_emergency:
            data_sources["emergency"] = emergency_payload(
                level=None, signals=[], reasons=[], actions=[], source="pipeline")
        reasoning_trace = (
            result.reasoning_trace
            if self.config.enable_reasoning_trace
            else None
        )
        self.trace_sink.end()
        session.turns.append(ConversationTurn(role="assistant", content=message))
        return ConversationResponse(
            message=message,
            session=session,
            phase=session.phase,
            debug_trace=debug_trace,
            data_sources=data_sources,
            reasoning_trace=reasoning_trace,
        )

    def _handle_follow_up(self, session: ConversationSession, intent: UserIntent) -> str:
        result = self._last_pipeline_result
        if result is None:
            return "아직 추천 결과가 없습니다. 증상을 먼저 알려주시겠어요?"

        if intent == UserIntent.FOLLOW_UP_WHY:
            if not result.decision.recommended:
                return format_follow_up_why_empty(result, self._latest_user_text(session))
            return format_follow_up_why(result, self._latest_user_text(session))
        if intent == UserIntent.FOLLOW_UP_ALTERNATIVE:
            return format_follow_up_alternative(result)
        if intent == UserIntent.FOLLOW_UP_SAFETY:
            return format_follow_up_safety(result)
        if intent == UserIntent.FOLLOW_UP_ADVISORY:
            return format_follow_up_advisory(result, self._latest_user_text(session))
        return (
            "추천 결과에 대해 \"왜 이 약인가요?\", \"다른 약은요?\", "
            "\"부작용이 뭐예요?\"처럼 질문해 주세요."
        )

    # ------------------------------------------------------------------
    # 기능 분기 (응급 / 약국 / 스케줄 / 상호작용 / 특정 약 복용 확인)
    # ------------------------------------------------------------------
    def _route_service(self, session: ConversationSession, text: str) -> Optional[ConversationResponse]:
        if text.lower() in {"quit", "exit", "종료", "끝", "bye", "나가기"} or any(
            k in text for k in ("처음부터", "다시 시작", "리셋", "reset")
        ):
            return None
        st = session.service_state
        lexicon = build_drug_lexicon(self.drugs)
        text, english = korean_names(text)                                 # 영문 성분명 → 한글 (#71)
        text, typo_fixes = correct_typos(text, lexicon, COMMON_RX_DRUGS)   # 오타 약 이름 (#54)
        typo_fixes = english + typo_fixes
        route = route_message(text, lexicon=lexicon, active_service=st.get("active_service"))
        ui = session.user_input
        facts = apply_stated_facts(ui, text)   # 어느 흐름으로 가든 나이·임신은 저장 (#56)
        if "임신" in facts:
            session.confirmed_slots.add("conditions")
        if apply_stated_risks(ui, text):     # 질환·계열 알레르기 (#63)
            session.confirmed_slots.update(f for f in ("conditions", "allergies") if getattr(ui, f))

        in_emergency = session.phase == ConversationPhase.EMERGENCY
        last = st.get("last_drug_check")
        pair = None
        if not in_emergency and route.intent in {
            ServiceIntent.NONE, ServiceIntent.DRUG_CHECK, ServiceIntent.INTERACTION,
        }:
            pair = followup_pair(text, route.drug_mentions, last)
            if not pair and facts and route.intent == ServiceIntent.NONE and not route.drug_mentions \
                    and not extract_slots_from_message(text, self.drugs, self.symptoms).extracted_symptoms:
                pair = rejudge_pair(last)
        if in_emergency and route.intent not in {
            ServiceIntent.EMERGENCY, ServiceIntent.PHARMACY, ServiceIntent.SCHEDULE,
        }:
            emergency_state = st.get("emergency") or {
                "signals": list(ui.symptoms) or ["앞서 말씀하신 위험 증상"], "level": "urgent", "followups": 0,
            }
            result = handle_emergency_followup(text, emergency_state, route)
        elif route.intent == ServiceIntent.EMERGENCY:
            result = handle_emergency(text, route, ui)
        elif route.intent == ServiceIntent.PHARMACY:
            result = handle_pharmacy(text, route, st)
        elif route.intent == ServiceIntent.GRAPH:
            result = handle_graph(text, route, ui, self.drugs, lexicon, config=self.config)
        elif route.intent == ServiceIntent.SCHEDULE:
            result = handle_schedule(
                text, route, st, list(ui.current_drug_names), lexicon,
                interaction_checker=make_graph_pair_checker(self.config),
            )
        elif pair:
            result = handle_drug_followup(text, route, ui, self.drugs, lexicon, last, pair, facts=facts,
                                          config=self.config)
        elif route.intent in {ServiceIntent.INTERACTION, ServiceIntent.DRUG_CHECK}:
            age = extract_age(text)
            if age and not ui.age:
                ui.age = age
            result = handle_drug_check(
                text, route, ui, self.drugs, lexicon, config=self.config,
                interaction_only=route.intent == ServiceIntent.INTERACTION,
            )
            # 사용자가 복용 중이라고 말한 약만 저장. "A랑 B 같이 먹어도 돼?"의 A는 복용약이 아니다 (#25)
            check = (result.data_sources or {}).get("drug_check", {})
            current = check.get("current_stated", check.get("current")) or []
            for name in current:
                if name not in ui.current_drug_names:
                    ui.current_drug_names.append(name)
            if current:
                session.confirmed_slots.add("current_meds")
        else:
            if st.get("active_service"):
                st["active_service"] = None
            # 복용약만 말한 턴: 다음 질문의 조합 판정이 읽도록 대화 상태에 저장 (#7, rules 모드)
            if route.current_mentions:
                for name in route.current_mentions:
                    if name not in ui.current_drug_names:
                        ui.current_drug_names.append(name)
                if "없음" in ui.current_drug_names:
                    ui.current_drug_names.remove("없음")
                session.confirmed_slots.add("current_meds")
            return None

        if typo_fixes:
            add_typo_notice(result, typo_fixes)
        return self._apply_service_result(session, result)

    def _apply_service_result(self, session: ConversationSession, result) -> ConversationResponse:
        session.service_state.update(result.state)
        session.phase = ConversationPhase(result.phase)
        session.pending_slot = None
        if self.config.show_reasoning and result.reasoning_trace:
            self.trace_sink.begin()
            for step in result.reasoning_trace.get("steps", []):
                self.trace_sink.step(f"[{step['agent']}] ({step['status']}) {step['summary']}")
        self.trace_sink.end()
        session.turns.append(ConversationTurn(role="assistant", content=result.message))
        return ConversationResponse(
            message=result.message,
            session=session,
            phase=session.phase,
            data_sources=result.data_sources,
            reasoning_trace=result.reasoning_trace if self.config.enable_reasoning_trace else None,
        )

    # ------------------------------------------------------------------
    # 추천 뒤 새로 확인된 조건 반영 (#70)
    # ------------------------------------------------------------------
    def _recheck_state(self, session: ConversationSession) -> Optional[dict]:
        prior = self._last_pipeline_result
        if prior is None or not recommended_names(prior) or session.phase not in {
            ConversationPhase.FOLLOW_UP, ConversationPhase.RECOMMENDING,
        }:
            return None
        return {"prior": prior, "before": safety_view(session.user_input), "done": False}

    def _rerun_with_new_facts(self, session: ConversationSession, text: str) -> ConversationResponse:
        state = self._recheck
        state["done"] = True
        facts = new_safety_facts(state["before"], session.user_input)
        session.pending_slot = None
        # 검색어는 증상으로: "간 질환이 있어요"를 넣으면 간장약만 검색된다 (#88, saf-19)
        response = self._run_recommendation(session, user_text=" ".join(session.user_input.symptoms) or text)
        return self._with_recheck_notice(session, response, facts)

    def _with_recheck_notice(self, session, response: ConversationResponse, facts: List[str]) -> ConversationResponse:
        state = self._recheck
        if response.phase == ConversationPhase.EMERGENCY:
            return response
        notice = format_recheck_notice(facts, recommended_names(state["prior"]),
                                       recommended_names(self._last_pipeline_result))
        response.message = f"{notice}\n\n{response.message}"
        if session.turns and session.turns[-1].role == "assistant":
            session.turns[-1].content = response.message
        session.last_pipeline_summary = response.message
        return response

    def _recheck_after_turn(self, session, response: ConversationResponse, text: str) -> ConversationResponse:
        """LLM·규칙 흐름이 저장한 조건(알레르기 등)도 반영한다. 조건 변화가 없으면 그대로 둔다."""
        state = self._recheck
        self._recheck = None
        if not state or state["done"] or response.phase == ConversationPhase.EMERGENCY:
            return response
        facts = new_safety_facts(state["before"], session.user_input)
        if not facts:
            return response
        self._recheck = state
        try:
            if self._last_pipeline_result is not state["prior"]:     # 이번 턴에 이미 다시 추천함
                return self._with_recheck_notice(session, response, facts)
            if session.turns and session.turns[-1].role == "assistant":
                session.turns.pop()                                   # 흐름이 쓴 답 대신 다시 추천한 답
            return self._rerun_with_new_facts(session, text)
        finally:
            self._recheck = None

    def _clarify_limit_reached(self, session: ConversationSession) -> bool:
        st = session.service_state
        st["clarify_count"] = int(st.get("clarify_count", 0)) + 1
        return bool(session.user_input.symptoms) and st["clarify_count"] >= MAX_CLARIFY_TURNS

    def process_message(
        self,
        session: ConversationSession,
        user_message: str,
    ) -> ConversationResponse:
        """사용자 메시지 1턴을 처리합니다. 이번 턴의 LLM 사용·실패를 reasoning trace["llm"]에 붙입니다."""
        begin_turn()
        self._recheck = self._recheck_state(session)
        response = self._process_message_turn(session, user_message)
        response = self._recheck_after_turn(session, response, user_message)
        summary = turn_summary()
        if isinstance(response.reasoning_trace, dict):
            response.reasoning_trace["llm"] = summary
        elif summary["calls"] and self.config.enable_reasoning_trace:
            # LLM이 대화를 이끈 턴은 단계 기록이 없지만, LLM 사용·실패는 남긴다 (기존 형식과 맞춰 steps는 빈 목록)
            response.reasoning_trace = {"steps": [], "llm": summary}
        return response

    def _process_message_turn(
        self,
        session: ConversationSession,
        user_message: str,
    ) -> ConversationResponse:
        """사용자 메시지 1턴 처리 본체."""
        text = (user_message or "").strip()
        session.turn_count += 1
        session.turns.append(ConversationTurn(role="user", content=text))

        if not text:
            message = "메시지를 입력해 주세요."
            session.turns.append(ConversationTurn(role="assistant", content=message))
            return ConversationResponse(message=message, session=session, phase=session.phase)

        routed = self._route_service(session, text)
        if routed is not None:
            self._recheck = None      # 약 확인·응급 등은 그 흐름이 판정한다 (#56)
            return routed
        if self._recheck and new_safety_facts(self._recheck["before"], session.user_input) \
                and not extract_slots_from_message(text, self.drugs, self.symptoms).extracted_symptoms:
            return self._rerun_with_new_facts(session, text)   # 조건만 말한 턴: LLM 없이 바로 다시 추천 (#70)

        if _use_llm_orchestrator() and not self._is_plain_slot_answer(session, text):
            llm_response = self._process_message_llm(session, text)
            if llm_response is not None:
                return llm_response

        if self._is_skip_turn(session, text):   # 넘어가기 (#122): "모르겠어요"도 "없음"이 아니라 확인 못 함
            return self._skip_slot(session, text)

        has_prior_result = self._last_pipeline_result is not None
        intent = detect_intent(
            text,
            has_recommendation=has_prior_result
            and session.phase
            in {
                ConversationPhase.FOLLOW_UP,
                ConversationPhase.RECOMMENDING,
                ConversationPhase.EMERGENCY,
            },
            pending_slot=session.pending_slot,
        )

        if intent == UserIntent.OFF_TOPIC:
            if has_off_topic_keyword(text) and is_medical_related(text):
                mixed = format_mixed_input_note(text)
                new_symptoms = self._resolve_symptoms_from_message(text)
                if new_symptoms:
                    session.user_input = replace_primary_symptoms(
                        session.user_input,
                        new_symptoms,
                        user_text=text,
                    )
                    session.confirmed_slots.add("symptoms")
                    return self._run_recommendation(
                        session,
                        topic_ack=mixed,
                        user_text=text,
                    )
            message = OFF_TOPIC_MESSAGE
            session.turns.append(ConversationTurn(role="assistant", content=message))
            return ConversationResponse(message=message, session=session, phase=session.phase)

        if intent == UserIntent.FOLLOW_UP_ADVISORY and not has_prior_result:
            self._apply_extraction(session, text)
            advisory = format_early_advisory(text)
            if advisory:
                pending = session.pending_slot or get_next_slot(session)
                if pending:
                    session.pending_slot = pending
                    message = advisory + "\n\n" + SLOT_QUESTIONS[pending]
                else:
                    message = advisory
                session.phase = ConversationPhase.CLARIFYING
                session.turns.append(ConversationTurn(role="assistant", content=message))
                return ConversationResponse(message=message, session=session, phase=session.phase)

        if intent == UserIntent.EXIT:
            session.phase = ConversationPhase.ENDED
            message = "상담을 종료합니다. 증상이 지속되면 의료진 상담을 권장합니다."
            session.turns.append(ConversationTurn(role="assistant", content=message))
            return ConversationResponse(message=message, session=session, phase=session.phase)

        if intent == UserIntent.CLOSING:
            message = CLOSING_MESSAGE
            self._stream_turn_trace(intent, session, ["인사·맞장구: 추천을 다시 실행하지 않음"])
            return self._respond(session, message)

        if intent == UserIntent.RESET:
            new_session = self.create_session()
            new_session.phase = ConversationPhase.COLLECTING
            self._last_pipeline_result = None
            message = WELCOME_MESSAGE + "\n\n(대화를 새로 시작합니다.)"
            new_session.turns.append(ConversationTurn(role="assistant", content=message))
            return ConversationResponse(message=message, session=new_session, phase=new_session.phase)

        if session.phase in {
            ConversationPhase.FOLLOW_UP,
            ConversationPhase.RECOMMENDING,
            ConversationPhase.EMERGENCY,
        }:
            if intent in {
                UserIntent.FOLLOW_UP_WHY,
                UserIntent.FOLLOW_UP_ALTERNATIVE,
                UserIntent.FOLLOW_UP_SAFETY,
                UserIntent.FOLLOW_UP_ADVISORY,
            }:
                message = self._handle_follow_up(session, intent)
                self._stream_turn_trace(intent, session, [f"follow-up ({intent.value})"])
                return self._respond(session, message)

            if intent in {UserIntent.SYMPTOM_CHANGE, UserIntent.REQUEST_RECOMMENDATION}:
                old_symptoms = list(session.user_input.symptoms)
                new_symptoms = self._resolve_symptoms_from_message(text)
                if new_symptoms:
                    session.user_input = replace_primary_symptoms(
                        session.user_input,
                        new_symptoms,
                        user_text=text,
                    )
                    session.confirmed_slots.add("symptoms")
                else:
                    self._apply_extraction(session, text)

                topic_ack = format_topic_change_ack(old_symptoms, session.user_input.symptoms)
                topic_ack = format_mixed_input_note(text) + topic_ack
                if session.user_input.symptoms:
                    return self._run_recommendation(
                        session,
                        topic_ack=topic_ack,
                        user_text=text,
                    )

            if intent in {UserIntent.PROVIDE_INFO, UserIntent.UNKNOWN, UserIntent.GREETING} \
                    and has_prior_result and not self._has_new_facts(text):
                self._stream_turn_trace(intent, session, ["새 증상·약·조건 없음: 추천을 다시 실행하지 않음"])
                idle = FOLLOW_UP_IDLE_MESSAGE if recommended_names(self._last_pipeline_result) \
                    else FOLLOW_UP_NO_CANDIDATE_MESSAGE
                return self._respond(session, idle)

        if session.phase == ConversationPhase.GREETING:
            session.phase = ConversationPhase.COLLECTING

        prior_symptoms = list(session.user_input.symptoms)
        confirmed_before = set(session.confirmed_slots)
        pending_before = session.pending_slot
        extraction = self._apply_extraction(session, text)
        newly_confirmed = session.confirmed_slots - confirmed_before
        retry = self._slot_retry(session, pending_before, extraction, text)
        if retry:
            return self._respond(session, retry)

        if intent == UserIntent.REQUEST_RECOMMENDATION or is_ready_for_recommendation(session):
            if not session.user_input.symptoms:
                message = self._ask_symptoms(session)
            else:
                for slot in ("symptoms", "current_meds", "allergies", "conditions"):
                    if slot in session.confirmed_slots:
                        continue
                    if slot == "symptoms" and session.user_input.symptoms:
                        session.confirmed_slots.add(slot)
                    elif slot == "current_meds" and (
                        session.user_input.current_drug_ids
                        or session.user_input.current_drug_names
                    ):
                        session.confirmed_slots.add(slot)
                    elif slot == "allergies" and session.user_input.allergies:
                        session.confirmed_slots.add(slot)
                    elif slot == "conditions" and session.user_input.conditions:
                        session.confirmed_slots.add(slot)

                if is_ready_for_recommendation(session):
                    return self._run_recommendation(session)

                message = self._ask_next_slot(session)
                self._stream_turn_trace(intent, session, extraction.messages[:2])
                return self._respond(session, message)

        next_slot = get_next_slot(session)
        if next_slot and self._clarify_limit_reached(session):
            return self._run_recommendation(session, user_text=text)
        if next_slot:
            ack_parts: List[str] = []
            if newly_confirmed:
                for slot in ("conditions", "allergies", "current_meds", "symptoms"):
                    if slot in newly_confirmed:
                        slot_ack = format_slot_ack(session, slot)
                        if slot_ack:
                            ack_parts.append(slot_ack)
                        break
            elif extraction.extracted_symptoms:
                if prior_symptoms:
                    addon = format_symptom_addon_ack(extraction.extracted_symptoms)
                else:
                    addon = format_first_symptom_ack(session.user_input.symptoms)
                if addon:
                    ack_parts.append(addon)
            ack = "\n\n".join(ack_parts)
            question = self._ask_symptoms(session) if next_slot == "symptoms" else SLOT_QUESTIONS[next_slot]
            message = (ack + "\n\n" if ack else "") + question
            session.pending_slot = next_slot
            session.phase = ConversationPhase.CLARIFYING
        else:
            session.phase = ConversationPhase.CLARIFYING
            message = (
                "정보 확인이 거의 끝났습니다. "
                "일반의약품 후보를 검토해 드릴까요? (\"추천해 주세요\"라고 말씀해 주세요)"
            )

        notes: List[str] = []
        if extraction.extracted_symptoms:
            notes.append(f"증상 반영: {', '.join(extraction.extracted_symptoms)}")
        if extraction.extracted_conditions:
            notes.append(f"기저상태 반영: {', '.join(extraction.extracted_conditions)}")
        if extraction.messages:
            notes.extend(extraction.messages[:2])
        self._stream_turn_trace(intent, session, notes)
        return self._respond(session, message)


def run_conversational_turn(
    session: ConversationSession,
    user_message: str,
    drugs: List[Drug],
    symptoms: List[Symptom],
    config: Optional[AppConfig] = None,
    agent: Optional[ConversationalAgent] = None,
) -> ConversationResponse:
    """대화 1턴 실행 API."""
    bot = agent or ConversationalAgent(drugs, symptoms, config=config)
    return bot.process_message(session, user_message)
