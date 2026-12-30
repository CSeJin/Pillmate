"""용법 대상 연령 (#175, label-age-v2): 금지 문장 없이 용법에만 '만 12세 이상'이 적힌 제품. DB 미접속."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "de" / "scripts"))
import graph_tools as G  # noqa: E402
import label_age as A  # noqa: E402
import load_graph as LG  # noqa: E402

import agents.safety.contraindication as C  # noqa: E402
from agents.core.models import Drug, UserInput  # noqa: E402
from agents.integrations.types import AssessOutcome, DataBackend  # noqa: E402

TYLENOL_POWDER = "만 12세 이상 소아 및 성인 : 1회 1~2포씩 1일 3-4회 (4-6시간 마다) 필요시 복용한다. 1일 최대 4그램을 넘지 않는다."


@pytest.mark.parametrize("usage, months", [
    (TYLENOL_POWDER, 144),
    ("성인 및 15세 이상 : 1회 1매 1일 1~2회 환부에 붙인다.", 180),
    ("성인 및 6세 이상의 소아 : 1회 1정", 72),
    ("만 8세 이상 어린이 및 성인 : 1일 1회, 1회 1정", 96),
    ("성인(15세 이상) 1회 1정, 만 11세 이상 15세 미만 1회 2/3정, 만 7세 이상 11세 미만 1회 1/2정", 84),   # 구간의 '미만'은 열림 아님
    ("만 4~11개월(7~9kg) 1회 2.5mL, 만 12~23개월 1회 3.5mL, 만 2~3세 1회 5mL", 4),                # 앞 단위 생략 구간
    ("만 12세 이상 및 성인 : 1일 1회 1캡슐. 3개월 이상 복용 시 의사와 상의", 144),                  # 기간은 나이 아님
    ("성인 및 만 12세 이상: 1회 1정. 고령자(65세 이상)는 감량한다.", 144),                           # 성인 구간 제외
    ("1일 3회 만 36개월 이상 ~만 8세 미만 : 1회 1정", 36),
    ("성인 및 24개월 이상 소아 : 1일 0.25 ～ 1 mg을 복용한다.", 24),
])
def test_usage_lower(usage, months):
    lim = A.usage_limit(usage)
    assert lim and (lim["months"], lim["level"]) == (months, "usage")


@pytest.mark.parametrize("usage", [
    "성인 1회 2정, 1일 3회 식후 복용한다.",                                         # 나이 없음
    "만 2~3세(12~15kg): 1회 5mL, 만 4~6세: 1회 7.5mL. 2세 미만의 영아는 의사의 진료를 받는다.",   # 더 어린 나이 말
    "성인 1회 2정, 소아는 연령에 따라 적절히 감량한다.",                              # 나이 없는 소아 용량
    "체중 1kg당 10mg을 1회 투여",                                                   # 체중별 용량
    "성인: 1회 1정. 고령자(65세 이상)는 감량한다.",                                   # 성인 구간만
    "1주 1회 도포한다. 손톱의 경우에는 6개월, 발톱의 경우에는 9~12개월이다.",           # 치료 기간 구간 (표본 X)
    "분만 후 또는 임신 4~6개월 사이에 유산 후 21일~28일 사이에 복용을 시작할 수 있다.",   # 임신 기간 (표본 X)
    "1일 1회 1정. 만일 2~3 개월 후에도 임신되지 않으면 용량을 반으로 줄인다.",              # 복용 기간 (표본 X)
])
def test_usage_open_or_none(usage):
    assert A.usage_limit(usage) is None


def test_open_in_one_source_wins_and_easy_usage_is_read():
    easy = "약품명: 타이레놀산500밀리그램 | 용법: 만 12세 이상 소아 및 성인 1회 1포 | 주의사항: 과민증"
    lim = A.usage_limit("", easy)
    assert (lim["months"], lim["source"]) == (144, "easy") and lim["evidence"].startswith("만 12세 이상")
    assert A.usage_limit("성인 1회 1포, 소아는 의사와 상의", easy) is None


def test_load_graph_row_has_usage():
    r = LG.label_age_row("1", {"sections": {"caution": "과민증 환자는 복용하지 말 것", "usage": TYLENOL_POWDER}})
    assert r["months"] is None
    assert (r["usage_months"], r["usage_rule"]) == (144, A.USAGE_RULE_VERSION) and "용법" in r["usage_source"]


def graph(profile_rows, label_row):
    g = object.__new__(G.DrugGraph)
    g._run = lambda q, **kw: [dict(r) for r in (label_row if q is G.Q_LABEL_AGE else profile_rows)]
    g.check_status = lambda seq: {"status": "CHECKABLE", "drug": {"is_active": True, "is_otc": True, "name": "x"}}
    g.check_current = lambda cur: []
    g.check_interactions = lambda cur, cand: []
    return g


USAGE = [{"drug_name": "타이레놀산500밀리그램(아세트아미노펜)", "months": None, "level": None, "evidence": None, "source": None,
          "source_url": "u", "usage_months": 144, "usage_evidence": "만 12세 이상 소아 및 성인 : 1회 1~2포",
          "usage_source": "식약처 e약은요 (제품 용법)"}]


def test_child_gets_usage_caution():
    rows = graph([], USAGE).check_profile("1", age=7)
    assert len(rows) == 1
    r = rows[0]
    assert (r["group"], r["level"], r["applies"], r["form_check"]) == ("PEDIATRIC", "usage", True, "product_label")
    assert r["message"] == "이 제품 용법은 만 12세 이상 기준입니다. 같은 성분의 어린이용 제품을 약사와 상의하세요."
    assert "제품 용법" in r["source"]
    assert graph([], USAGE).assess([], "1", age=7)["verdict"] == "CAUTION"


@pytest.mark.parametrize("age", [30, 12, None])
def test_usage_no_row_when_in_range_or_age_unknown(age):
    g = graph([], USAGE)
    assert g.check_profile("1", age=age) == []
    assert g.assess([], "1", age=age)["verdict"] == "OK"


def test_ban_sentence_takes_priority_over_usage():
    both = [{**USAGE[0], "months": 144, "level": "ban", "evidence": "12세 미만의 소아는 이 약을 복용하지 마십시오.",
             "source": "식약처 e약은요 (제품 주의사항)"}]
    r = graph([], both).check_profile("1", age=7)[0]
    assert r["level"] == "ban"


def test_usage_applies_when_lower_ban_does_not():
    low_ban = [{**USAGE[0], "months": 24, "level": "ban", "evidence": "2세 미만은 복용하지 마십시오",
                "source": "식약처 허가정보 (제품 주의사항)"}]
    assert graph([], low_ban).check_profile("1", age=7)[0]["level"] == "usage"
    assert graph([], low_ban).check_profile("1", age=1)[0]["level"] == "ban"


def test_dur_pediatric_hit_takes_priority():
    dur = [{"code": "D1", "ingredient": "x", "drug_name": "y", "product_flagged": False, "group": "PEDIATRIC",
            "group_name": "소아·청소년", "level": "caution", "max_age_months": 180, "age_unknown": False,
            "reasons": ["소아 주의"], "forms": None}]
    rows = graph(dur, USAGE).check_profile("1", age=7)
    assert [r["code"] for r in rows] == ["D1"]


def test_usage_finding_excludes_from_recommendation(monkeypatch):
    cand = Drug(drug_id="1", name_ko="타이레놀산500밀리그램", name_en=None, ingredient=["아세트아미노펜"], indications="발열",
                dosage="", warnings="", category=None, updated_date=None, combination_contraindication=[], parent_text="")
    user = UserInput(symptoms=["발열"], age=7)
    graph_client = SimpleNamespace(backend=DataBackend.NEO4J)
    for level, applies, blocked in (("usage", True, True), ("caution", True, False)):
        out = AssessOutcome(ok=True, attempted_neo4j=True, backend=DataBackend.NEO4J,
                            payload={"verdict": "CAUTION", "findings": [
                                {"type": "restriction", "group": "PEDIATRIC", "level": level, "applies": applies,
                                 "message": "용법"}]})
        monkeypatch.setattr(C, "run_neo4j_assess", lambda *a, _o=out, **k: _o)
        check = C.check_drug_contraindication(user, cand, [cand], graph_client=graph_client)
        assert check.blocked is blocked, level
