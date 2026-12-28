"""추천 답변 끝에 한계 안내 문장을 템플릿 그대로 붙인다 (#85)."""
import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from agents.core.config import load_config
from agents.conversation.conversation_agent import ConversationalAgent
from agents.conversation.conversation_formatter import LIMIT_NOTICE, format_recommendation_message, with_limit_notice
from agents.core.models import UserInput

OFF = {"USE_LLM": "false", "OPENAI_API_KEY": "", "USE_LLM_ORCHESTRATOR": "false",
       "USE_DE_VECTOR": "false", "USE_DE_GRAPH": "false", "SERVICE_VECTOR_SEARCH": "false"}

EXPECTED = ("이 추천은 허가된 효능·효과에 해당 증상이 적혀 있는 약을 안내한 것으로, "
            "가장 알맞은 약이라는 뜻은 아닙니다. 복용 전 약사와 상담하세요.")


def _result(names):
    recs = [SimpleNamespace(
        retrieval=SimpleNamespace(drug=SimpleNamespace(name_ko=n, indications="두통", dosage="1회 1정", warnings=""),
                                  matched_symptoms=["두통"]),
        risk_level="low") for n in names]
    return SimpleNamespace(is_emergency=False, user_input=UserInput(symptoms=["두통"]), decision=SimpleNamespace(recommended=recs, rejected=[], messages=[]),
                           trace_steps=[], data_provenance=None, reasoning_trace=None)


def _run(result, polished=None):
    with patch.dict(os.environ, OFF):
        agent = ConversationalAgent([], [], config=load_config())
        session = agent.create_session()
        session.user_input = UserInput(symptoms=["두통"])
        with patch("agents.conversation.conversation_agent.run_enhanced_pipeline_core", return_value=result), \
                patch("agents.conversation.conversation_agent.provenance_to_dict", return_value={}):
            if polished is None:
                return agent._run_recommendation(session, user_text="머리가 아파요")
            with patch.object(agent, "_polish_message", return_value=polished):
                return agent._run_recommendation(session, user_text="머리가 아파요")


def test_notice_text_is_fixed():
    assert LIMIT_NOTICE == EXPECTED


def test_rules_recommendation_ends_with_notice():
    response = _run(_result(["타이레놀정", "이부프로펜정"]))
    assert response.message.endswith("\n\n" + EXPECTED)
    assert response.message.count(EXPECTED) == 1


@pytest.mark.parametrize("polished", [
    "타이레놀정이 두통에 가장 알맞은 약이에요.",                 # LLM이 안내를 빼고 다듬음
    f"타이레놀정을 고려해 보세요.\n\n{EXPECTED}",                  # LLM이 안내를 그대로 옮김
])
def test_llm_recommendation_ends_with_notice_once(polished):
    response = _run(_result(["타이레놀정"]), polished=polished)
    assert response.message.endswith("\n\n" + EXPECTED)
    assert response.message.count(EXPECTED) == 1


def test_no_recommendation_has_no_notice():
    response = _run(_result([]))
    assert EXPECTED not in response.message


def test_draft_does_not_carry_notice():
    """초안에는 넣지 않는다: LLM이 다듬는 대상이 되지 않게."""
    assert EXPECTED not in format_recommendation_message(_result(["타이레놀정"]))


def test_with_limit_notice_is_idempotent():
    once = with_limit_notice("추천 답변")
    assert with_limit_notice(once) == once
