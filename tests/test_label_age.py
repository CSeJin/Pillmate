"""허가정보 제품별 연령 금기 (#160): 추출 규칙(label_age)·그래프 판정(check_profile)·답변 문장."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "de" / "scripts"))
import graph_tools as G  # noqa: E402
import label_age as A  # noqa: E402
import load_graph as LG  # noqa: E402

TYLENOL = ("주의사항: 이 약에 과민증, 소화성궤양, 간장애, 알코올을 복용한 사람, "
           "12세 미만의 소아는 이 약을 복용하지 마십시오.")


@pytest.mark.parametrize("text, months, level", [
    (TYLENOL, 144, "ban"),                                                      # '주의사항'의 '의사'는 조건 아님
    ("2. 다음 환자에는 투여하지 말 것: 1) 이 약에 과민증 2) 만 2세 미만의 영아 3) 소화성 궤양", 24, "ban"),
    ("3개월 미만의 영아는 의사의 지시 없이 복용하지 마십시오.", 3, "caution"),
    ("2세 이하의 소아는 복용하지 마십시오", 36, "ban"),                            # 이하 → N+1
    ("신생아에게는 투여하지 않는다.", 1, "ban"),
    ("2세 이상의 소아 및 2세 미만 영아는 복용하지 마십시오", 24, "ban"),             # '이상의'의 '상의'는 조건 아님
    ("생후 4주 미만의 신생아에게는 사용하지 마십시오.", 1, "ban"),
])
def test_age_limit(text, months, level):
    lim = A.age_limit(text)
    assert lim and (lim["months"], lim["level"]) == (months, level)


@pytest.mark.parametrize("text", [
    "이 약을 투여 후 3개월 미만에는 임신하지 않도록 한다.",          # 기간
    "7세 이상 15세 미만에게 투여하지 않는다.",                        # 구간
    "3. 소아에 대한 투여: 6세 미만 소아에 대한 안전성은 확립되지 않았다.",   # 금지 아님·안전성 미확립
    "어린이의 손이 닿지 않는 곳에 보관하십시오. 65세 이상 고령자는 상의할 것.",
    "소아는 복용하지 마십시오.",                                       # 나이 없음
])
def test_no_age_limit(text):
    assert A.age_limit(text) is None


def test_highest_age_wins_and_evidence_is_clause():
    text = "다음 사람은 복용하지 말 것: 1) 3개월 미만의 영아 2) 과민증, 12세 미만의 소아, 알코올을 복용한 사람은 이 약을 복용하지 마십시오."
    lim = A.age_limit(text)
    assert lim["months"] == 144
    assert lim["evidence"].startswith("12세 미만의 소아") and "복용하지 마십시오" in lim["evidence"]
    assert "과민증" not in lim["evidence"]


def test_load_graph_row_clears_when_none():
    assert LG.label_age_row("1", {"sections": {"caution": "보관에 주의"}}) == \
        {"item_seq": "1", "months": None, "level": None, "evidence": None, "source": None, "rule": None,
         "usage_months": None, "usage_evidence": None, "usage_source": None, "usage_rule": None}
    r = LG.label_age_row("2", {"sections": {"caution": TYLENOL}})
    assert (r["months"], r["level"], r["rule"]) == (144, "ban", A.RULE_VERSION)
    assert "label_age" in LG.LOAD_ORDER and LG.LOAD_ORDER.index("label_age") > LG.LOAD_ORDER.index("drugs")


def graph(profile_rows, label_row):
    g = object.__new__(G.DrugGraph)
    g._run = lambda q, **kw: [dict(r) for r in (label_row if q is G.Q_LABEL_AGE else profile_rows)]
    return g


LABEL = [{"drug_name": "타이레놀정500밀리그람(아세트아미노펜)", "months": 144, "level": "ban", "source": "식약처 e약은요 (제품 주의사항)",
          "evidence": "12세 미만의 소아는 이 약을 복용하지 마십시오.", "source_url": "u"}]


def test_child_gets_label_restriction():
    rows = graph([], LABEL).check_profile("202106092", age=7)
    assert len(rows) == 1
    r = rows[0]
    assert (r["group"], r["level"], r["applies"], r["form_check"]) == ("PEDIATRIC", "ban", True, "product_label")
    assert "제품 주의사항" in r["source"] and "12세 미만" in r["message"] and "어린이용 제품" in r["message"]


@pytest.mark.parametrize("age, applies", [(30, False), (12, False), (None, None), (11.5, True)])
def test_label_restriction_applies_by_age(age, applies):
    assert graph([], LABEL).check_profile("1", age=age)[0]["applies"] is applies


def test_dur_pediatric_ban_takes_priority():
    dur = [{"code": "D1", "ingredient": "아세트아미노펜", "drug_name": "타이레놀8시간이알서방정", "product_flagged": True,
            "group": "PEDIATRIC", "group_name": "소아·청소년", "level": "ban", "max_age_months": 144,
            "age_unknown": False, "reasons": ["서방형 소아 금기"], "forms": None}]
    rows = graph(dur, LABEL).check_profile("1", age=7)
    assert [r["code"] for r in rows] == ["D1"]


def test_no_label_value_no_row():
    assert graph([], []).check_profile("1", age=7) == []


def test_assess_bans_child():
    g = graph([], LABEL)
    g.check_status = lambda seq: {"status": "CHECKABLE", "drug": {"is_active": True, "is_otc": True, "name": "x"}}
    g.check_current = lambda cur: []
    g.check_interactions = lambda cur, cand: []
    assert g.assess([], "202106092", age=7)["verdict"] == "BAN"
    assert g.assess([], "202106092", age=30)["verdict"] == "OK"
    unknown = g.assess([], "202106092", age=None)          # 나이 모름: 판정은 OK, 제한은 참고로 남음
    assert unknown["verdict"] == "OK"
    assert [f["applies"] for f in unknown["findings"] if f["type"] == "restriction"] == [None]


def test_caution_message():
    m = G.label_age_message(3, "caution", None)
    assert m.startswith("이 제품 주의사항(식약처)에 3개월 미만은 의사·약사와 상의 없이") and "어린이용 제품" in m


EASY = "약품명: 타이레놀정500밀리그람 | 용법: 만 12세 이상 소아 및 성인 | " \
       "주의사항: 이 약에 과민증, 알코올을 복용한 사람, 12세 미만의 소아는 이 약을 복용하지 마십시오. | 보관: 습기"


def test_easy_drug_text_is_second_source():
    r = LG.label_age_row("202106092", {"sections": {"caution": "1. 경고: 매일 세잔 이상 술을 마시는 사람"}}, EASY)
    assert (r["months"], r["level"]) == (144, "ban") and "e약은요" in r["source"]
    rows = LG.label_age_rows([{"metadata": {"item_seq": "202106092"}, "sections": {}}],
                             [{"metadata": {"item_seq": "202106092"}, "text": EASY}])
    assert rows[0]["months"] == 144


def test_higher_age_source_wins_and_usage_is_not_read():
    lim = A.best_limit("다음 사람은 복용하지 말 것: 1) 3개월 미만의 영아", EASY)
    assert (lim["months"], lim["source"]) == (144, "easy")
    assert A.easy_caution(EASY).startswith("주의사항:") and "용법" not in A.easy_caution(EASY)


def test_nursing_infant_is_not_patient_age():
    text = "다음 사람은 복용하지 말 것: 2) 수유부(모유중으로 이행되어 영아에게 설사를 유발할 수 있으므로 수유를 중단한다)"
    assert A.age_limit(text) is None
