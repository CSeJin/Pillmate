"""알레르기 성분을 피해 대체 약을 찾는다 (#83)."""
from types import SimpleNamespace

import pytest

from agents.safety.contraindication import allergy_excluded, allergy_hits
from agents.integrations.mapping import build_symptom_queries
from agents.core.models import Drug, UserInput
from agents.safety.safety_rules import active_rules, apply_stated_risks
from agents.conversation.slot_extractor import extract_slots_from_message
from tests.test_recheck_after_recommendation import chat  # noqa: F401


@pytest.mark.parametrize("text, name", [
    ("타이레놀 알레르기 있어요", "타이레놀"),
    ("부루펜 알러지예요", "부루펜"),
    ("타이레놀 먹으면 두드러기 나요", "타이레놀"),
    ("게보린 알레르기 있어요", "게보린"),
])
def test_drug_name_allergy_is_stored(text, name):
    ui = UserInput(symptoms=[])
    apply_stated_risks(ui, text)
    extracted = extract_slots_from_message(text, [], [])
    assert set(ui.allergies + extracted.user_input.allergies) == {name}
    assert name not in extracted.user_input.current_drug_names


@pytest.mark.parametrize("text", ["타이레놀 먹는데 꽃가루 알레르기 있어요", "타이레놀 알레르기는 없어요"])
def test_drug_name_not_marked_as_allergy(text):
    ui = UserInput(symptoms=[])
    apply_stated_risks(ui, text)
    assert "타이레놀" not in ui.allergies


def test_brand_name_allergy_matches_ingredient_and_family_rule():
    assert allergy_hits(["타이레놀"], ["아세트아미노펜"]) == ["타이레놀"]
    assert allergy_hits(["부루펜"], ["덱시부프로펜"]) == ["부루펜"]
    assert [r["id"] for r in active_rules(UserInput(symptoms=[], allergies=["부루펜"]))] == ["nsaid_allergy"]


def test_allergy_drug_is_removed_from_search_query():
    ui = UserInput(symptoms=["두통"], allergies=["이부프로펜"])
    assert build_symptom_queries(ui, "이부프로펜 알레르기가 있는데 머리가 아파요") == ["두통", "머리가 아파요"]


@pytest.mark.parametrize("ingredients, excluded", [
    (["이부프로펜"], True), (["나프록센"], True), (["아세트아미노펜"], False), ([], False),
])
def test_allergy_excluded_at_retrieval(ingredients, excluded):
    drug = Drug.__new__(Drug)
    drug.__dict__.update(name_ko="시험정", ingredient=ingredients, label_contraindications=[])
    assert allergy_excluded(UserInput(symptoms=[], allergies=["이부프로펜 계열 알레르기", "이부프로펜"]), drug) is excluded


def test_drug_name_allergy_after_recommendation_refilters(chat):  # noqa: F811
    agent, session, calls = chat
    response = agent.process_message(session, "타이레놀 알레르기 있어요")
    assert len(calls) == 1 and "타이레놀" in calls[0].allergies
    assert response.message.startswith("※ 말씀하신 타이레놀 알레르기")
