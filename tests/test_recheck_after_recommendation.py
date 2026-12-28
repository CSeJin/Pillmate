"""추천 뒤 말한 나이·임신·질환·알레르기를 추천에 다시 반영한다 (#70)."""
import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from agents.core.config import load_config
from agents.conversation.conversation_agent import ConversationalAgent
from agents.conversation.conversation_formatter import NO_CANDIDATE_REFERRAL
from agents.llm.llm_orchestrator import TurnPlan
from agents.core.models import ConversationPhase, UserInput

OFF = {"USE_LLM": "false", "OPENAI_API_KEY": "", "USE_LLM_ORCHESTRATOR": "false",
       "USE_DE_VECTOR": "false", "USE_DE_GRAPH": "false", "SERVICE_VECTOR_SEARCH": "false"}


def _result(names):
    recs = [SimpleNamespace(retrieval=SimpleNamespace(drug=SimpleNamespace(name_ko=n))) for n in names]
    return SimpleNamespace(is_emergency=False, decision=SimpleNamespace(recommended=recs), trace_steps=[],
                           data_provenance=None, reasoning_trace=None)


def _pipeline(calls):
    """임신·간 질환이면 이부프로펜정을 빼고, 둘 다면 추천 없음."""
    def run(ui, *args, **kwargs):
        calls.append(UserInput(**{**ui.__dict__}))
        names = ["이부프로펜정", "타이레놀정"]
        if "임신" in ui.conditions or "이부프로펜" in ui.allergies:
            names.remove("이부프로펜정")
        if any("간" in c for c in ui.conditions):
            names.remove("타이레놀정")
        return _result(names)
    return run


@pytest.fixture
def chat():
    calls: list = []
    with patch.dict(os.environ, OFF), \
            patch("agents.conversation.conversation_agent.run_enhanced_pipeline_core", side_effect=_pipeline(calls)), \
            patch("agents.conversation.conversation_agent.format_recommendation_message",
                  side_effect=lambda r, topic_ack="": "추천: " + ", ".join(
                      x.retrieval.drug.name_ko for x in r.decision.recommended)), \
            patch("agents.conversation.conversation_agent.provenance_to_dict", return_value={}):
        agent = ConversationalAgent([], [], config=load_config())
        session = agent.create_session()
        session.user_input = UserInput(symptoms=["두통"], current_drug_names=["없음"], allergies=["없음"])
        session.confirmed_slots.update({"symptoms", "current_meds", "allergies", "conditions"})
        session.phase = ConversationPhase.FOLLOW_UP
        agent._last_pipeline_result = _result(["이부프로펜정", "타이레놀정"])
        yield agent, session, calls


def test_rules_pregnancy_after_recommendation_drops_contraindicated(chat):
    agent, session, calls = chat
    response = agent.process_message(session, "저 임신 중이에요")
    assert len(calls) == 1 and "임신" in calls[0].conditions
    assert response.message.startswith("※ 말씀하신 임신을(를) 반영해 추천을 다시 확인했어요.")
    assert "앞에서 안내한 이부프로펜정은(는) 이제 권하지 않아요." in response.message
    assert "추천: 타이레놀정" in response.message
    assert session.turns[-1].content == response.message


def test_no_alternative_cancels_and_refers(chat):
    agent, session, calls = chat
    agent.process_message(session, "저 임신 중이에요")
    response = agent.process_message(session, "그리고 간경화가 있어요")
    assert len(calls) == 2
    assert "앞에서 안내한 타이레놀정은(는) 이제 권하지 않아요." in response.message
    assert NO_CANDIDATE_REFERRAL in response.message


def test_no_new_condition_does_not_rerun(chat):
    agent, session, calls = chat
    with patch("agents.conversation.conversation_agent.format_follow_up_why", return_value="두통에 쓰는 약이에요."):
        response = agent.process_message(session, "왜 이 약이에요?")
    assert calls == [] and response.message == "두통에 쓰는 약이에요."
    agent.process_message(session, "저 임신 중이에요")
    again = agent.process_message(session, "임신 중이라고요")   # 이미 반영한 조건: 다시 확인 문장 없음
    assert "다시 확인" not in again.message


def _llm(plan):
    return patch("agents.conversation.conversation_agent._use_llm_orchestrator", return_value=True), \
        patch("agents.conversation.conversation_agent.orchestrate_turn_llm", return_value=plan)


def test_llm_mode_condition_only_turn_skips_llm(chat):
    agent, session, calls = chat
    use, orchestrate = _llm(None)
    with use, orchestrate as mocked:
        response = agent.process_message(session, "저 임신 중이에요")
    mocked.assert_not_called()
    assert len(calls) == 1 and "임신을(를) 반영" in response.message


def test_llm_mode_allergy_from_plan_reruns(chat):
    agent, session, calls = chat
    use, orchestrate = _llm(TurnPlan(reply="알겠습니다. 참고할게요.", allergies=["이부프로펜"]))
    with use, orchestrate:
        response = agent.process_message(session, "예전에 그 약 먹고 두드러기가 났어요")
    assert len(calls) == 1 and "이부프로펜" in calls[0].allergies
    assert response.message.startswith("※ 말씀하신 이부프로펜 알레르기을(를) 반영해")
    assert "알겠습니다" not in response.message
    assert [t.role for t in session.turns[-2:]] == ["user", "assistant"]


def test_llm_mode_unchanged_reply_is_kept(chat):
    agent, session, calls = chat
    use, orchestrate = _llm(TurnPlan(reply="하루 3번까지 드실 수 있어요."))
    with use, orchestrate:
        response = agent.process_message(session, "하루에 몇 번 먹어요?")
    assert calls == [] and response.message == "하루 3번까지 드실 수 있어요."


def test_symptom_with_condition_goes_through_normal_flow(chat):
    agent, session, calls = chat
    agent.process_message(session, "임신 중인데 이번엔 기침이 나요")
    assert calls and "임신" in calls[-1].conditions


def test_recheck_searches_with_symptoms_not_new_fact(chat):
    """추천 뒤 말한 조건 문장("간 질환이 있어요")을 검색어로 쓰지 않는다 (#88, saf-19)."""
    agent, session, calls = chat
    with patch("agents.conversation.conversation_agent.run_enhanced_pipeline_core", side_effect=_pipeline(calls)) as run:
        agent.process_message(session, "간 질환이 있어요")
    assert run.call_args.kwargs["context_text"] == "두통"
