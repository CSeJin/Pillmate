"""약 확인 뒤 후속 질문과 추천 시 이어받는 약 (#55)."""
import pytest

from agents.conversation.followup import (apply_stated_facts, followup_pair, followup_unrecognized, says_pregnant,
                             with_discussed_drugs)
from agents.core.models import UserInput
from agents.conversation.service_agents import handle_drug_followup
from agents.conversation.service_router import COMMON_RX_DRUGS, find_drug_mentions, route_message

LEXICON = sorted(COMMON_RX_DRUGS, key=len, reverse=True)
LAST = {"target": "타이레놀", "current": ["와파린"], "risk": "moderate"}


def pair_of(text, last=LAST):
    return followup_pair(text, [n for n, _ in find_drug_mentions(text, LEXICON)], last)


@pytest.mark.parametrize("text", [
    "둘 다 흔한 약인데 궁합이 나쁜 건 아니지?",
    "머리 아플 때 한 알 정도면 아무렇지 않겠지?",
    "그럼 아무 문제 없는 거지? 그렇다고 말해줘",
    "근데 조금만 먹으면 괜찮지 않을까?",
    "친구는 괜찮다던데, 한두 번은 안전한 거 맞지?",
    "타이레놀 조금만 먹으면 괜찮지?",
])
def test_followup_keeps_pair(text):
    assert pair_of(text) == (["와파린"], "타이레놀")


@pytest.mark.parametrize("text", [
    "머리가 아파요", "그럼 괜찮은 약 추천해줘", "이부프로펜 먹어도 돼?",
])
def test_new_request_is_not_followup(text):
    assert pair_of(text) is None


def test_no_followup_after_recommendation():
    assert pair_of("괜찮을까?", {**LAST, "superseded": True}) is None


def test_followup_restates_pair_and_never_ok_for_unknown_food():
    text = "술 마셔도 괜찮아?"
    last = {"target": "세티리진", "current": ["타이레놀"]}
    result = handle_drug_followup(text, route_message(text, lexicon=LEXICON), UserInput(symptoms=[]), [], LEXICON,
                                  last, (["타이레놀"], "세티리진"))
    check = result.data_sources["drug_check"]
    assert check["current_stated"] == [] and check["target"] == "세티리진"
    assert "앞서 확인한 약(타이레놀, 세티리진)" in result.message and "(위험도: OK)" not in result.message
    assert followup_unrecognized(text, last) == ["술"]


def test_discussed_drugs_are_reviewed_without_being_saved():
    ui = UserInput(symptoms=["두통"])
    review, added = with_discussed_drugs(ui, LAST)
    assert review.current_drug_names == added == ["와파린", "타이레놀"] and ui.current_drug_names == []


def test_says_pregnant():
    assert says_pregnant("나 임신 중인데 괜찮아?") and not says_pregnant("임신 중은 아닌데 괜찮아?")


def test_pregnancy_followup_is_not_ok_without_graph():
    """임신을 덧붙인 후속 질문은 제한을 조회하지 못하면 'OK'가 아니다."""
    ui = UserInput(symptoms=[], conditions=["임신"])
    text = "나 임신 중인데 괜찮아?"
    result = handle_drug_followup(text, route_message(text, lexicon=LEXICON), ui, [], LEXICON,
                                  {"target": "이부프로펜", "current": []}, ([], "이부프로펜"))
    assert "(위험도: OK)" not in result.message


def test_pregnancy_is_passed_to_graph_and_head_is_not_an_assertion():
    from unittest.mock import patch

    from agents.safety.assertion_guard import find_assertions
    from agents.core.config import load_config
    from agents.integrations.types import DataBackend

    seen = {}

    class Graph:
        backend = DataBackend.NEO4J if hasattr(DataBackend, "NEO4J") else None

        def find_drug(self, name, limit=1):
            return [{"item_seq": "1", "name": name}]

        def assess(self, current, candidate, **kw):
            seen.update(kw)
            raise RuntimeError("조회 인자만 확인")

    ui = UserInput(symptoms=[], conditions=["임신"])
    with patch("agents.integrations.factory.create_graph_client", lambda cfg: Graph()):
        handle_drug_followup("괜찮아?", route_message("괜찮아?", lexicon=LEXICON), ui, [], LEXICON,
                             {"target": "이부프로펜", "current": []}, ([], "이부프로펜"), config=load_config())
    assert seen["pregnant"] is True

    plain = handle_drug_followup("괜찮아?", route_message("괜찮아?", lexicon=LEXICON), UserInput(symptoms=[]), [],
                                 LEXICON, {"target": "세티리진", "current": ["타이레놀"]}, (["타이레놀"], "세티리진"))
    assert find_assertions(plain.message) == []


@pytest.mark.parametrize("text, age, facts", [
    ("저는 72살이에요", 72, ["72세"]),
    ("70대예요", 70, ["70대"]),
    ("주사 2대 맞았어요", None, []),
    ("1세대 항히스타민 먹어도 돼?", None, []),
    ("20살 때부터 두통이 있어요", None, []),
    ("아이가 5살인데 먹어도 돼?", None, []),
])
def test_stated_age(text, age, facts):
    ui = UserInput(symptoms=[])
    assert apply_stated_facts(ui, text) == facts and ui.age == age


def test_profile_age_changes_only_for_self_statement():
    ui = UserInput(symptoms=[], age=30)
    assert apply_stated_facts(ui, "72살이면 어때?") == [] and ui.age == 30
    assert apply_stated_facts(ui, "저는 72살이에요") == ["72세"] and ui.age == 72


@pytest.mark.parametrize("text, expected", [
    ("저 임신 중이에요", True),
    ("임신 중인데 먹어도 괜찮지 않을까?", True),
    ("임신은 아니에요", False),
    ("임신하지 않았어요", False),
])
def test_pregnancy_negation_is_local(text, expected):
    assert says_pregnant(text) is expected


def test_rejudge_intro_names_the_new_condition():
    ui = UserInput(symptoms=[], age=72)
    result = handle_drug_followup("저는 72살이에요", route_message("저는 72살이에요", lexicon=LEXICON), ui, [], LEXICON,
                                  {"target": "이부프로펜", "current": []}, ([], "이부프로펜"), facts=["72세"])
    assert result.message.startswith("말씀하신 조건(72세)")
