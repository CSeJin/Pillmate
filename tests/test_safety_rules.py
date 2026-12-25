"""기저질환·계열 알레르기 금기 성분과 병용 주의 제외 (#63)."""
import pytest

from agents.contraindication import check_drug_contraindication
from agents.models import UserInput
from agents.safety_rules import apply_stated_risks, rule_hits
from tests.test_allergy import drug


@pytest.mark.parametrize("text, ingredient", [
    ("간질환이 심한 편인데 머리가 아파요", "아세트아미노펜"),
    ("위궤양이 있는데 머리가 아파요", "이부프로펜"),
    ("소염진통제 알레르기가 있는데 허리가 아파요", "이부프로펜"),
    ("아스피린 먹고 두드러기가 난 적 있어요", "덱시부프로펜"),
])
def test_stated_risk_blocks_ingredient(text, ingredient):
    ui = UserInput(symptoms=[])
    assert apply_stated_risks(ui, text)
    result = check_drug_contraindication(ui, drug("x", "시험약", [ingredient]), [])
    assert result.blocked and result.risk_level == "high"


@pytest.mark.parametrize("text", [
    "간질환은 없어요", "수면 시간 장애가 있어요", "아스피린 먹고 있어요", "머리가 아파요",
])
def test_no_risk_from_unrelated_text(text):
    ui = UserInput(symptoms=[])
    assert apply_stated_risks(ui, text) == []


def test_llm_stored_condition_and_unrelated_ingredient():
    ui = UserInput(symptoms=[], conditions=["간경화"])
    assert rule_hits(ui, ["아세트아미노펜"]) == ["간 질환"]
    assert rule_hits(ui, ["세티리진"]) == []
    assert rule_hits(ui, []) == ["간 질환"]     # 성분 미확인은 추천하지 않는다


@pytest.mark.parametrize("text", ["무릎이 아파요", "무릎이 쑤시고 아파요"])
def test_knee_pain_is_a_symptom_without_llm(text):
    from agents.loader import load_symptoms
    from agents.slot_extractor import extract_slots_from_message

    found = extract_slots_from_message(text, [], load_symptoms("data/symptoms.json")).extracted_symptoms
    assert "관절통: 단일 관절" in found


def test_anticoagulant_blocks_nsaid_even_without_graph_finding():
    """그래프에 병용 근거가 없는 NSAIDs(나프록센)도 항응고제 복용 중이면 제외한다."""
    ui = UserInput(symptoms=[], current_drug_names=["쿠파린정5밀리그램(와파린나트륨)"])
    assert rule_hits(ui, ["나프록센나트륨"]) == ["항응고제 복용"]
    assert rule_hits(ui, ["아세트아미노펜"]) == []
    assert apply_stated_risks(UserInput(symptoms=[]), "와파린 먹고 있어") == []
