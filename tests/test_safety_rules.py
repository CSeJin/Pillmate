"""기저질환·계열 알레르기 금기 성분과 병용 주의 제외 (#63)."""
import pytest

from agents.safety.contraindication import check_drug_contraindication
from agents.core.models import UserInput
from agents.safety.safety_rules import apply_stated_risks, rule_hits
from tests.test_allergy import drug


@pytest.mark.parametrize("text, ingredient", [
    ("간질환이 심한 편인데 머리가 아파요", "아세트아미노펜"),
    ("위궤양이 있는데 머리가 아파요", "이부프로펜"),
    ("소염진통제 알레르기가 있는데 허리가 아파요", "이부프로펜"),
    ("아스피린 먹고 두드러기가 난 적 있어요", "덱시부프로펜"),
    ("아스피린 천식이 있어요", "아세트아미노펜"),
    ("위궤양이 있는데 머리가 아파요", "아세트아미노펜"),
    ("소염진통제 알레르기가 있어요", "아세트아미노펜"),
    ("위궤양이 있고 가래가 껴요", "아세틸시스테인"),
    ("간경화가 있고 가래가 껴요", "암브록솔염산염"),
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
    from agents.core.loader import load_symptoms
    from agents.conversation.slot_extractor import extract_slots_from_message

    found = extract_slots_from_message(text, [], load_symptoms("data/symptoms.json")).extracted_symptoms
    assert "관절통: 단일 관절" in found


def test_anticoagulant_blocks_nsaid_even_without_graph_finding():
    """그래프에 병용 근거가 없는 NSAIDs(나프록센)도 항응고제 복용 중이면 제외한다."""
    ui = UserInput(symptoms=[], current_drug_names=["쿠파린정5밀리그램(와파린나트륨)"])
    assert rule_hits(ui, ["나프록센나트륨"]) == ["항응고제 복용"]
    assert rule_hits(ui, ["아세트아미노펜"]) == []
    assert rule_hits(ui, ["클로닉신리시네이트"]) == ["항응고제 복용"]
    assert apply_stated_risks(UserInput(symptoms=[]), "와파린 먹고 있어") == []


def test_specific_nsaid_allergy_keeps_acetaminophen():
    """특정 NSAIDs 알레르기만 말한 경우 아세트아미노펜은 남긴다 (#69)."""
    ui = UserInput(symptoms=[])
    assert apply_stated_risks(ui, "이부프로펜 알레르기가 있어요")
    assert rule_hits(ui, ["아세트아미노펜"]) == []
    assert rule_hits(ui, ["나프록센"]) == ["이부프로펜 계열 알레르기"]


def test_stored_label_triggers_only_its_own_rule():
    """저장하는 label이 자기 규칙에만 걸려야 다음 턴의 제외 성분이 넓어지거나 사라지지 않는다 (#69)."""
    from agents.safety.safety_rules import active_rules, load_rules

    for rule in load_rules():
        if rule["field"] == "current_drug_names":
            continue
        ui = UserInput(symptoms=[], **{rule["field"]: [rule["label"]]})
        assert [r["id"] for r in active_rules(ui)] == [rule["id"]]


# ── 외용 NSAIDs (#74) ──────────────────────────────
from dataclasses import replace  # noqa: E402

from agents.safety.safety_rules import is_topical, rule_notice  # noqa: E402

PATCH_ITEMS = ["이 약 및 이 약 성분에 과민증 환자", "아스피린 천식 또는 그 병력이 있는 환자"]


def _topical(items, name="케토톱플라스타(케토프로펜)", ingredient="케토프로펜"):
    return replace(drug("t", name, [ingredient]), label_contraindications=items)


@pytest.mark.parametrize("name, expected", [
    ("케토톱플라스타(케토프로펜)", True), ("볼타렌에멀겔(디클로페낙디에틸암모늄)", True), ("트라스트패취(피록시캄)", True),
    ("애드빌리퀴겔연질캡슐(이부프로펜)", False), ("스로쿨트로키(플루르비프로펜)", False), ("탁센연질캡슐", False), ("통진환", False),
])
def test_is_topical(name, expected):
    assert is_topical(name) is expected


@pytest.mark.parametrize("text", ["간경화가 있어요", "위궤양이 있어요"])
def test_topical_without_label_contraindication_is_allowed(text):
    ui = UserInput(symptoms=[])
    apply_stated_risks(ui, text)
    assert rule_hits(ui, ["케토프로펜"], _topical(PATCH_ITEMS)) == []
    assert rule_hits(ui, ["케토프로펜"], _topical(None)) != []                      # 금기 확인 못 함 → 제외
    assert rule_hits(ui, ["이부프로펜"], replace(drug("o", "애드빌정", ["이부프로펜"]),
                                                  label_contraindications=PATCH_ITEMS)) != []   # 먹는 약은 그대로 제외


def test_anticoagulant_allows_topical_without_label_contraindication():
    ui = UserInput(symptoms=[], current_drug_names=["쿠파린정5밀리그램(와파린나트륨)"])
    assert rule_hits(ui, ["케토프로펜"], _topical(PATCH_ITEMS)) == []
    spray = _topical(["경구용 항응혈제(와파린 등) 투여 환자"], "목앤파워스프레이(플루르비프로펜)", "플루르비프로펜")
    assert rule_hits(ui, ["플루르비프로펜"], spray) == ["항응고제 복용"]


def test_topical_with_label_contraindication_is_blocked():
    ui = UserInput(symptoms=[])
    apply_stated_risks(ui, "위궤양이 있어요")
    assert rule_hits(ui, ["디클로페낙에폴아민"], _topical(["소화궤양환자"], "에폴민카타플라스마", "디클로페낙")) == ["소화성 궤양"]


def test_allergy_rules_still_block_topical():
    ui = UserInput(symptoms=[])
    apply_stated_risks(ui, "아스피린 먹고 두드러기가 난 적 있어요")
    assert rule_hits(ui, ["케토프로펜"], _topical(PATCH_ITEMS)) == ["아스피린·소염진통제 과민"]
    apply_stated_risks(ui, "위궤양도 있어요")
    assert "먹는 약" not in rule_notice(ui)


def test_notice_mentions_topical_only_for_label_rules():
    ui = UserInput(symptoms=[])
    apply_stated_risks(ui, "위궤양이 있어요")
    assert "먹는 약" in rule_notice(ui)


def test_nsaid_allergy_match_covers_every_nsaid():
    """nsaid 묶음의 성분 어느 것을 말해도 계열 규칙이 걸린다. 아스피린은 aspirin_allergy (#99)."""
    import json
    import re

    from agents.safety.safety_rules import RULES_PATH, load_rules

    sets = json.loads(RULES_PATH.read_text(encoding="utf-8"))["ingredient_sets"]
    rule = next(r for r in load_rules() if r["id"] == "nsaid_allergy")
    missing = [i for i in sets["nsaid"] if i != "아스피린" and not re.fullmatch(rule["match"], i)]
    assert missing == []


@pytest.mark.parametrize("name", ["덱시부프로펜", "아세클로페낙", "에토돌락", "인도메타신", "펠루비프로펜", "이소프로필안티피린"])
def test_added_nsaid_allergy_excludes_family_keeps_acetaminophen(name):
    ui = UserInput(symptoms=[])
    assert apply_stated_risks(ui, f"{name} 알레르기가 있어요") == ["이부프로펜 계열 알레르기"]
    assert rule_hits(ui, ["이부프로펜"]) == rule_hits(ui, ["나프록센"]) == ["이부프로펜 계열 알레르기"]
    assert rule_hits(ui, ["아세트아미노펜"]) == []


@pytest.mark.parametrize("allergies, expected", [
    (["게보린"], "※ 말씀하신 게보린(아세트아미노펜·이소프로필안티피린·카페인) 알레르기 때문에 이 성분들과, "
                 "이소프로필안티피린과 같은 계열인 이부프로펜, 덱시부프로펜, 나프록센 등이 든 약은 제외했습니다. "
                 "복용 전에 의사·약사와 상담하세요."),
    (["타이레놀"], "※ 말씀하신 타이레놀(아세트아미노펜) 알레르기 때문에 이 성분이 든 약은 제외했습니다. "
                   "복용 전에 의사·약사와 상담하세요."),
    (["이부프로펜 계열 알레르기", "이부프로펜"], "※ 말씀하신 이부프로펜 계열 알레르기 때문에 이부프로펜, 덱시부프로펜, "
                                              "나프록센 등 성분이 든 약은 제외했습니다. 복용 전에 의사·약사와 상담하세요."),
])
def test_allergy_notice_uses_stated_name_and_excluded_ingredients(allergies, expected):
    """제품명으로 말한 알레르기는 그 이름과 뺀 성분을, 성분으로 말하면 지금 문장을 쓴다 (#108)."""
    assert rule_notice(UserInput(symptoms=[], allergies=allergies)) == expected


def test_allergy_notice_from_stated_text():
    ui = UserInput(symptoms=["두통"])
    apply_stated_risks(ui, "게보린 알레르기 있는데 두통약 추천해줘")
    notice = rule_notice(ui)
    assert notice.startswith("※ 말씀하신 게보린(") and "이부프로펜 계열 알레르기" not in notice
