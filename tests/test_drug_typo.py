"""오타 약 이름 보정과 미인식 상대 약 (#54)."""
import pytest

from agents.pipeline.drug_typo import correct_typos, unrecognized_operands
from agents.conversation.service_agents import handle_drug_check
from agents.conversation.service_router import COMMON_RX_DRUGS, ServiceIntent, route_message
from agents.core.models import UserInput

LEXICON = sorted(COMMON_RX_DRUGS, key=len, reverse=True)


@pytest.mark.parametrize("text, wrong, right", [
    ("이브프로펜이랑 메토트렉세이트 같이 먹어도 돼?", "이브프로펜", "이부프로펜"),
    ("와파린 먹는데 이부프로팬 먹어도 돼?", "이부프로팬", "이부프로펜"),
])
def test_corrects_one_vowel_typo(text, wrong, right):
    fixed, fixes = correct_typos(text, LEXICON, COMMON_RX_DRUGS)
    assert fixes == [(wrong, right)] and wrong not in fixed
    assert route_message(fixed, lexicon=LEXICON).intent in {ServiceIntent.INTERACTION, ServiceIntent.DRUG_CHECK}


@pytest.mark.parametrize("text", [
    "이부프로펜 먹어도 돼?",
    "머리가 아프고 열이 나요",
    "바나나프로펜 먹어도 돼?",      # 초성까지 다르면 보정하지 않는다
])
def test_leaves_other_text_alone(text):
    assert correct_typos(text, LEXICON, COMMON_RX_DRUGS) == (text, [])


@pytest.mark.parametrize("text, expected", [
    ("가나다라랑 이부프로펜 같이 먹어도 돼?", ["가나다라"]),
    ("혈압약 먹는데 이부프로펜 먹어도 돼?", ["혈압약"]),
    ("와파린 먹는데 이부프로펜 먹어도 돼?", []),
    ("이부프로펜이랑 메토트렉세이트 같이 먹어도 돼?", []),
    ("타이레놀정이랑 같이 세티리진 먹어도 돼?", []),
])
def test_unrecognized_operands(text, expected):
    assert unrecognized_operands(text, LEXICON) == expected


def test_no_ok_verdict_when_a_drug_is_unrecognized():
    text = "가나다라랑 이부프로펜 같이 먹어도 돼?"
    result = handle_drug_check(text, route_message(text, lexicon=LEXICON), UserInput(symptoms=[]), [], LEXICON)
    check = result.data_sources["drug_check"]
    assert "(위험도: 확인 불가)" in result.message and "가나다라" in result.message
    assert check["verdict_available"] is False and check["unrecognized"] == ["가나다라"]
