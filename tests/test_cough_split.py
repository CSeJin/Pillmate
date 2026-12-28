"""마른기침은 진해제, 가래는 거담제 묶음으로 (#110). DB 미접속."""
import pytest

from agents.core.config import load_config
from agents.pipeline.efficacy_filter import allowed_atc
from agents.core.loader import load_symptoms
from agents.conversation.slot_extractor import canonical_symptom, extract_slots_from_message

SYMPTOMS = load_symptoms(load_config().data_dir / "symptoms.json")
NAMES = [s.name for s in SYMPTOMS]


def _rules(text):
    return extract_slots_from_message(text, [], SYMPTOMS).extracted_symptoms


@pytest.mark.parametrize("text,expected", [
    ("마른기침이 계속 나요", "마른기침"),                 # sym-06
    ("헛기침이 자꾸 나요", "마른기침"),
    ("가래 없는 기침이 나요", "마른기침"),
    ("가래가 끓고 잘 안 뱉어져요", "가래"),               # sym-14
    ("가래 기침이 나요", "가래"),
    ("기침이 나요", "성인의 기침"),                      # 그냥 기침은 그대로
])
def test_rules_cough_kind(text, expected):
    assert _rules(text) == [expected]


@pytest.mark.parametrize("term,expected", [
    ("마른기침", "마른기침"), ("마른 기침", "마른기침"), ("기침", "성인의 기침"), ("가래 기침", "가래"),
])
def test_llm_cough_terms(term, expected):
    assert canonical_symptom(term, NAMES) == expected


def test_groups():
    dry = allowed_atc(["마른기침"])
    phlegm = allowed_atc(["가래"])
    assert "R05D" in dry and "R05C" not in dry
    assert "R05C" in phlegm and "R05D" not in phlegm
    assert allowed_atc(["성인의 기침"]) == ("R05",)


def test_generic_pain_rules_unchanged():
    assert _rules("배가 아파요") == ["통증"]
    assert _rules("치질 통증이 있어요") == ["치질"]
