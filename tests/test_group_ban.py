"""확인된 환자군 금지(임부금기·특정연령대금기·제품 연령 금기)는 위험도 '금기' (#162)."""
from agents.conversation.service_agents import _compose_drug_answer
from tests.regression.safety_case import verdict_from

PED = {"group": "소아·청소년", "code": "PEDIATRIC", "level": "ban", "applies": True, "ingredient": None,
       "source": "식약처 e약은요 (제품 주의사항)", "message": "이 제품 주의사항(식약처)에 12세 미만은 복용하지 않도록 적혀 있습니다."}
PREG = {"group": "임부", "code": "PREGNANT", "level": "ban", "applies": True, "ingredient": "이부프로펜",
        "source": "식약처 DUR", "message": "임신 30주 이상 사용 금지"}
ELD = {"group": "노인(65세 이상)", "code": "ELDERLY", "level": "caution", "applies": True, "ingredient": "이부프로펜",
       "source": "식약처 DUR", "message": "노인에게 주의가 필요한 성분입니다."}
BAN_FINDING = {"type": "contraindication", "level": "ban", "pair": ["메토트렉세이트", "이부프로펜"],
               "message": "병용금기", "source": "식약처 DUR"}


def answer(main, restrictions, risk_key="ban", findings=(), current=(), age=None):
    return "\n".join(_compose_drug_answer(
        main=main, current=list(current), risk_key=risk_key, findings=list(findings), restrictions=restrictions,
        conditional=[], allergy_flag=[], graph_unchecked=False, unmapped=[], unrecognized=[],
        no_meds=True, no_conditions=True, age=age, products=[], evid=[]))


def test_child_ban_headline():
    text = answer("타이레놀", [PED], age=7)
    assert text.startswith("**타이레놀은 7세에게는 복용하지 않는 약입니다.** (위험도: 금기)")
    assert "어린이용 제품" in text and "함께 써도 되는 약" not in text and "병용금기 조합" not in text


def test_pregnancy_ban_headline():
    text = answer("이부프로펜", [PREG])
    assert text.startswith("**이부프로펜은 임신 중에는 복용하지 않는 약입니다.** (위험도: 금기)")
    assert "임신 중 쓸 수 있는 약" in text


def test_interaction_ban_keeps_combination_headline():
    text = answer("이부프로펜", [PREG], findings=[BAN_FINDING], current=["메토트렉세이트"])
    assert "병용금기 조합입니다" in text.splitlines()[0] and "[임부]" in text


def check(findings=(), restrictions=()):
    return {"drug_check": {"findings": list(findings), "restrictions": list(restrictions), "layout": "verdict"}}


def test_verdict_counts_confirmed_group_ban():
    assert verdict_from(check(restrictions=[PED]), "").kind == "BAN"
    assert verdict_from(check(restrictions=[ELD]), "").kind == "OK"          # 노인주의는 금기 아님
    assert verdict_from(check(findings=[BAN_FINDING]), "").kind == "BAN"
