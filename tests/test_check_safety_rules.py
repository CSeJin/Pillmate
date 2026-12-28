"""허가정보 금기 문장 파서와 규칙 근거 (#69)."""
from agents.safety.safety_rules import load_keep_reasons, load_rules
from agents.safety.safety_rules import contraindication_items
from de.scripts.checks.check_safety_rules import build_products, ingredient_evidence

# 원문에는 '2.'의 점이 빠진 경우가 있다
CAUTION = ("1. 경고: 위장관 궤양이 나타날 수 있다. 2 다음과 같은 사람은 이 약을 복용하지 말 것: "
           "1) 위장관 궤양 환자 2) 심한 간장애 환자 3 다음과 같은 사람은 이 약을 복용하기 전에 의사와 상의할 것: "
           "1) 간장애 또는 그 병력이 있는 환자 2) 와파린을 복용하는 환자")


def test_only_contraindication_items():
    assert contraindication_items(CAUTION) == ["위장관 궤양 환자", "심한 간장애 환자"]


def test_evidence_level_and_scope():
    products = build_products([
        ("1", "시험정(이부프로펜)", "summary", 0, "약품명: 시험정 | 주성분: 이부프로펜 | 효능: 두통"),
        ("1", "시험정(이부프로펜)", "caution", 0, "약품명: 시험정 | 주의사항: " + CAUTION),
        ("2", "시험겔", "summary", 0, "약품명: 시험겔 | 주성분: 케토프로펜 | 효능: 염좌"),
    ])
    assert ingredient_evidence(products, "이부프로펜", "궤양")["level"] == "금기"
    assert ingredient_evidence(products, "이부프로펜", "와파린")["level"] == "주의·상담"
    assert ingredient_evidence(products, "케토프로펜", "궤양")["scope"] == "외용"


def test_keep_reasons_refer_to_rule_ingredients():
    assert set(load_keep_reasons()) <= {i for r in load_rules() for i in r["ingredients"]}


def test_nbsp_heading_is_parsed():
    assert contraindication_items("1. 다음과&nbsp;같은&nbsp;사람은&nbsp;이&nbsp;약을&nbsp;사용하지&nbsp;말&nbsp;것.: 1) 과민증 환자") == ["과민증 환자"]
