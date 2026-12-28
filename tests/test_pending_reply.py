"""답 없이 "기다려 주세요"로 끝나는 답 차단 (#57)."""
import pytest

from agents.safety.assertion_guard import ASK_DRUG_NOTICE, strip_pending
from agents.conversation.service_router import COMMON_RX_DRUGS, ServiceIntent, route_message

LEXICON = sorted(COMMON_RX_DRUGS, key=len, reverse=True)


@pytest.mark.parametrize("reply", [
    "이부프로펜과 와파린의 조합에 대해 성분 조합을 확인해보겠습니다. 잠시만 기다려 주세요.",
    "타이레놀과 세티리진의 조합에 대해 확인해보겠습니다. 조금만 기다려 주세요.",
    "성분 조합을 확인하겠습니다.",
])
def test_pending_only_reply_becomes_a_question(reply):
    text, found = strip_pending(reply)
    assert found and text == ASK_DRUG_NOTICE


def test_keeps_the_question_that_follows():
    text, found = strip_pending("확인해 볼게요. 어떤 증상이 있으신가요?")
    assert found and text == "어떤 증상이 있으신가요?"


def test_normal_reply_is_unchanged():
    reply = "현재 어떤 증상이 불편하신지 말씀해 주시겠어요?"
    assert strip_pending(reply) == (reply, [])


@pytest.mark.parametrize("text", ["이부프로펜 안전해?", "타이레놀이랑 술은 어떤가요?", "세티리진 졸리나요?"])
def test_question_with_drug_name_goes_to_drug_check(text):
    assert route_message(text, lexicon=LEXICON).intent == ServiceIntent.DRUG_CHECK


@pytest.mark.parametrize("text", [
    "아세트아미노펜 알레르기가 있어요. 열이 나요", "타이레놀 말고 다른 약 추천해줄래?", "와파린 먹고 있는데 머리가 아파요", "왜 타이레놀인가요?",
])
def test_other_requests_stay(text):
    assert route_message(text, lexicon=LEXICON).intent != ServiceIntent.DRUG_CHECK
