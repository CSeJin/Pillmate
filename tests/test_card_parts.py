"""카드용 템플릿 문장 (#168): drug_check의 verdict·notes·advice·restriction_lines·conditional_lines,
1순위 후보 caution_notice. 문장은 답변(content)과 같은 템플릿이어야 한다."""
from types import SimpleNamespace as NS

from agents.conversation.response_payload import _candidate
from agents.conversation.service_agents import _compose_drug_answer

PED = {"group": "소아·청소년", "code": "PEDIATRIC", "level": "ban", "applies": True, "ingredient": None,
       "source": "식약처 e약은요 (제품 주의사항)", "message": "이 제품 주의사항(식약처)에 12세 미만은 복용하지 않도록 적혀 있습니다."}
ELD_A = {"group": "노인", "code": "ELDERLY", "level": "caution", "applies": None, "ingredient": "아세트아미노펜",
         "source": "식약처 DUR", "message": "노인에게 주의가 필요한 성분입니다."}
ELD_C = dict(ELD_A, ingredient="카페인")


def compose(**kw):
    args = dict(main="타이레놀", current=[], risk_key="low", findings=[], restrictions=[], conditional=[],
                allergy_flag=[], graph_unchecked=False, unmapped=[], unrecognized=[], no_meds=True,
                no_conditions=True, age=None, products=[], evid=[])
    args.update(kw)
    parts = {}
    lines = _compose_drug_answer(**args, parts=parts)
    return "\n".join(lines), parts


def test_parts_match_content():
    text, parts = compose(risk_key="ban", restrictions=[PED], age=7, conditional=[ELD_A, ELD_C])
    assert text.startswith(f"**{parts['verdict']}** (위험도: 금기)")
    assert parts["advice"] and all(f"- {a}" in text for a in parts["advice"])
    assert [r["group"] for r in parts["restriction_lines"]] == ["소아·청소년"]
    assert parts["restriction_lines"][0]["level"] == "ban"
    # 같은 환자군·등급은 한 줄로 합침 (#123)
    [cond] = parts["conditional_lines"]
    assert cond["label"] and f"- {cond['label']}: {cond['text']}" in text
    assert "아세트아미노펜" in cond["text"] and "카페인" in cond["text"]
    assert parts["notes"] == []


def test_parts_without_parts_arg_is_same_text():
    text, _ = compose(risk_key="ban", restrictions=[PED], age=7)
    plain = "\n".join(_compose_drug_answer(
        main="타이레놀", current=[], risk_key="ban", findings=[], restrictions=[PED], conditional=[],
        allergy_flag=[], graph_unchecked=False, unmapped=[], unrecognized=[], no_meds=True,
        no_conditions=True, age=7, products=[], evid=[]))
    assert text == plain


def test_notes_graph_down_and_ok():
    text, parts = compose(risk_key="unknown", current=["와파린"], graph_unchecked=True)
    assert parts["notes"] == ["약물 상호작용 데이터(Graph DB)에 연결되지 않아 병용금기·병용 주의를 확인하지 못했습니다."]
    assert f"- {parts['notes'][0]}" in text
    _, ok = compose()
    assert len(ok["notes"]) == 1 and "모든 상호작용이 담긴 것은 아닙니다" in ok["notes"][0]


def test_candidate_caution_notice_rank1_only():
    drug = NS(drug_id="1", name_ko="A정", ingredient=[], indications="효능", dosage="용법", warnings="주의")
    item = NS(retrieval=NS(drug=drug, matched_symptoms=["두통"]), risk_level="medium",
              caution_causes=["current_drug"], discussed_overlap=[])
    ui = NS(current_drug_names=["와파린"], discussed_drug_names=[], allergies=[])
    top = _candidate(1, item, ui)
    assert top["caution_notice"] == ["드시는 약(와파린)과(와) 함께 드실 때 주의가 필요해요(병용 주의). 복용 전 약사에게 확인해 주세요."]
    assert "caution_notice" not in _candidate(2, item, ui)
    item.risk_level = "low"
    assert "caution_notice" not in _candidate(1, item, ui)
