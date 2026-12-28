"""#103 남은 일: 처방명 꼴이 아닌 생약 판별, "통증"이 구체 증상(치질)을 이기지 않게. DB 미접속."""
import pytest

import agents.pipeline.efficacy_filter as E
from agents.core.config import load_config
from agents.pipeline.efficacy_filter import allowed_atc, is_herbal
from agents.core.loader import load_symptoms
from agents.conversation.slot_extractor import canonical_symptom, extract_slots_from_message

SYMPTOMS = load_symptoms(load_config().data_dir / "symptoms.json")
NAMES = [s.name for s in SYMPTOMS]


@pytest.fixture
def herbs(monkeypatch):
    monkeypatch.setattr(E, "herb_ingredients", lambda: frozenset({"석고", "길경", "감초", "작약"}))


def test_all_herb_ingredients_is_herbal(herbs):
    assert is_herbal("지펙트세립", "R05", ["석고", "길경"])
    assert is_herbal("가스트큐정", "A02X", ["감초", "작 약"])         # 띄어쓰기 무시


def test_mixed_or_substance_is_not_herbal(herbs):
    assert not is_herbal("혜민고카타플라스마", "M02A", ["감초", "살리실산글리콜"])   # 합성 성분이 섞이면 아님
    assert not is_herbal("감초정", "A02BX05", ["감초"])                            # ATC 7자리 = 특정 성분
    assert not is_herbal("이름만정", "R05", [])                                     # 성분 모르면 아님


def test_no_herb_file_keeps_old_rule(monkeypatch):
    monkeypatch.setattr(E, "herb_ingredients", lambda: frozenset())
    assert not is_herbal("지펙트세립", "R05", ["석고", "길경"])
    assert is_herbal("부채표십신탕액", "R05X", [])                                   # 이름 끝 "탕액"


@pytest.mark.parametrize("term,context,expected", [
    ("통증", "치질 때문에 항문이 아파요 없어요", "치질"),          # LLM이 부위 없이 "통증"만 준 경우 (llm sym-38)
    ("항문 통증", "", "치질"),
    ("치질 통증", "", "치질"),
    ("배 통증", "치질 때문에 항문이 아파요", "통증"),              # 다른 부위면 앞 대화를 보지 않는다
    ("통증", "어깨가 결려요", "통증"),
])
def test_pain_does_not_beat_specific_symptom(term, context, expected):
    assert canonical_symptom(term, NAMES, context) == expected


def test_rules_pain_and_hemorrhoid():
    assert extract_slots_from_message("치질 통증이 있어요", [], SYMPTOMS).extracted_symptoms == ["치질"]
    assert extract_slots_from_message("배가 아파요", [], SYMPTOMS).extracted_symptoms == ["통증"]
    assert allowed_atc(["치질"]) == ("C05",)
