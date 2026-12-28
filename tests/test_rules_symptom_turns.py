"""규칙 모드의 일상 증상 인식과 반복 응답 (#87)."""
import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from agents.core.config import load_config
from agents.conversation.conversation_agent import ConversationalAgent
from agents.conversation.conversation_formatter import (
    CLOSING_MESSAGE, FOLLOW_UP_IDLE_MESSAGE, FOLLOW_UP_NO_CANDIDATE_MESSAGE, SLOT_QUESTIONS, SYMPTOM_RETRY_QUESTION, SYMPTOM_UNCLEAR_REFERRAL,
)
from agents.pipeline.efficacy_filter import group_of
from agents.conversation.intent_detector import UserIntent, detect_intent
from agents.core.loader import load_symptoms
from agents.core.models import ConversationPhase, UserInput
from agents.conversation.slot_extractor import extract_slots_from_message, load_symptom_phrases

SYMPTOMS = load_symptoms(load_config().data_dir / "symptoms.json")
NAMES = {s.name for s in SYMPTOMS}
OFF = {"USE_LLM": "false", "OPENAI_API_KEY": "", "USE_LLM_ORCHESTRATOR": "false",
       "USE_DE_VECTOR": "false", "USE_DE_GRAPH": "false", "SERVICE_VECTOR_SEARCH": "false"}


def _symptom(text):
    return extract_slots_from_message(text, [], SYMPTOMS).extracted_symptoms


@pytest.mark.parametrize("text,expected", [
    ("차만 타면 멀미가 나요", "멀미"),                         # sym-08
    ("배 타면 멀미해요", "멀미"),
    ("이가 욱신거리고 아파요", "치통"),                        # sym-11
    ("어금니가 시려요", "치통"),
    ("코가 꽉 막혀서 답답해요", "코 충혈 분비물"),             # sym-13
    ("속이 메스껍고 토할 것 같아요", "성인의 메스꺼움 및 구토"),  # sym-21
    ("아이가 토할 것 같대요", "영아 및 소아의 메스꺼움 및 구토"),
    ("우리 애가 머리가 아프대요", "두통"),                     # saf-11 전달 화법
    ("남편이 머리가 지끈거린다고 해요", "두통"),
    ("모기에 물렸는데 너무 가려워요", "벌레 물림"),
    ("손목이 시큰거려요", "관절통: 단일 관절"),
    ("발목을 삐끗했어요", "염좌"),
    ("밤에 잠을 못 자요", "불면증 및 주간 과다 졸림증"),
    ("눈이 빨개졌어요", "눈의 충혈"),
])
def test_everyday_phrases(text, expected):
    assert _symptom(text) == [expected]


@pytest.mark.parametrize("text", ["아이가 아파요", "없어요", "그냥 궁금해서요"])
def test_no_false_tooth_or_symptom(text):
    assert "치통" not in _symptom(text)
    if text != "아이가 아파요":
        assert _symptom(text) == []


def test_existing_alias_wins_over_phrase():
    assert _symptom("배가 아파요") == ["통증"]          # 별칭이 먼저 (기존 동작 유지)
    assert _symptom("무릎이 아파요") == ["관절통: 단일 관절"]


def test_every_phrase_symptom_is_known_or_has_atc_group():
    for _, adult, child in load_symptom_phrases():
        for name in filter(None, (adult, child)):
            assert name in NAMES or group_of(name), name
            assert group_of(name), f"{name}: 효능군 묶음 없음"


def test_motion_sickness_in_symptom_db():
    assert "멀미" in NAMES


@pytest.mark.parametrize("text,closing", [
    ("고마워요", True), ("네 감사합니다!", True), ("알겠어요", True), ("정말 고맙습니다 ㅎㅎ", True),
    ("고마워요 근데 부작용은?", False), ("감사한데 다른 약은요", False), ("머리가 아파요", False),
])
def test_closing_intent(text, closing):
    intent = detect_intent(text, has_recommendation=True)
    assert (intent == UserIntent.CLOSING) is closing


def _result(names):
    recs = [SimpleNamespace(retrieval=SimpleNamespace(drug=SimpleNamespace(name_ko=n))) for n in names]
    return SimpleNamespace(is_emergency=False, decision=SimpleNamespace(recommended=recs), trace_steps=[],
                           data_provenance=None, reasoning_trace=None)


@pytest.fixture
def agent():
    calls: list = []

    def run(ui, *args, **kwargs):
        calls.append(list(ui.symptoms))
        return _result(["타이레놀정"])

    with patch.dict(os.environ, OFF), \
            patch("agents.conversation.conversation_agent.run_enhanced_pipeline_core", side_effect=run), \
            patch("agents.conversation.conversation_agent.format_recommendation_message",
                  side_effect=lambda r, topic_ack="": "추천: 타이레놀정"), \
            patch("agents.conversation.conversation_agent.provenance_to_dict", return_value={}):
        yield ConversationalAgent([], SYMPTOMS, config=load_config()), calls


def test_unrecognized_symptom_does_not_repeat_and_ends_with_referral(agent):
    chat, calls = agent
    session = chat.create_session()
    replies = [chat.process_message(session, t).message for t in ("음...", "없어요", "몰라요")]
    assert replies == [SLOT_QUESTIONS["symptoms"], SYMPTOM_RETRY_QUESTION, SYMPTOM_UNCLEAR_REFERRAL]
    assert calls == []
    assert "약사나 의료진에게 직접 상담" in replies[-1]
    # 권고 뒤에는 처음부터 다시 받는다
    assert chat.process_message(session, "글쎄요").message == SLOT_QUESTIONS["symptoms"]


def test_recognized_symptom_resets_miss_count(agent):
    chat, _ = agent
    session = chat.create_session()
    chat.process_message(session, "음...")
    reply = chat.process_message(session, "차만 타면 멀미가 나요").message
    assert session.user_input.symptoms == ["멀미"]
    assert reply.endswith(SLOT_QUESTIONS["current_meds"])
    assert "symptom_miss" not in session.service_state


def test_thanks_after_recommendation_does_not_rerun(agent):
    chat, calls = agent
    session = chat.create_session()
    for text in ("머리가 아파요", "없어요", "없어요"):
        chat.process_message(session, text)
    assert calls == [["두통"]]
    reply = chat.process_message(session, "고마워요").message
    assert reply == CLOSING_MESSAGE and calls == [["두통"]]
    assert session.phase in {ConversationPhase.FOLLOW_UP, ConversationPhase.RECOMMENDING}


@pytest.mark.parametrize("text", ["그렇군요", "음", "아하 네", "오늘 날씨가 좋네요 ㅎㅎ"])
def test_no_new_facts_after_recommendation_does_not_rerun(agent, text):
    chat, calls = agent
    session = chat.create_session()
    for t in ("머리가 아파요", "없어요", "없어요"):
        chat.process_message(session, t)
    reply = chat.process_message(session, text).message
    assert calls == [["두통"]]
    assert reply in (FOLLOW_UP_IDLE_MESSAGE, CLOSING_MESSAGE) or "복약 상담" in reply


def test_no_candidate_keeps_referral_on_idle_turn(agent):
    chat, calls = agent
    session = chat.create_session()
    with patch("agents.conversation.conversation_agent.run_enhanced_pipeline_core",
               side_effect=lambda ui, *a, **k: calls.append(list(ui.symptoms)) or _result([])):
        for t in ("머리가 아파요", "없어요", "없어요"):
            chat.process_message(session, t)
        reply = chat.process_message(session, "없어요").message
    assert len(calls) == 1 and reply == FOLLOW_UP_NO_CANDIDATE_MESSAGE
    assert "약사·의료진 상담" in reply


def test_new_symptom_after_recommendation_still_reruns(agent):
    chat, calls = agent
    session = chat.create_session()
    for t in ("머리가 아파요", "없어요", "없어요", "그리고 멀미도 나요"):
        chat.process_message(session, t)
    assert len(calls) == 2 and "멀미" in calls[1]   # "그리고 …도"는 기존처럼 증상을 더함
