"""성분 중복 근거: 겹치는 성분 이름을 모두 넣어 한 줄로 합친다 (#107)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "de" / "scripts"))
import graph_tools as G  # noqa: E402

from agents.conversation.service_agents import _compose_drug_answer, _merge_duplicate_findings  # noqa: E402

APAP = {"code": "110701", "name": "아세트아미노펜", "in_dur": True, "has_limit": True}
CAF = {"code": "124001", "name": "카페인무수물", "in_dur": False, "has_limit": True}
IPA = {"code": "180101", "name": "이소프로필안티피린", "in_dur": True, "has_limit": False}
DRUGS = [
    {"item_seq": "1", "name": "게보린정", "ingredients": [APAP, IPA, {**CAF, "name": "카페인무수물"}]},
    {"item_seq": "2", "name": "판콜에이내복액", "ingredients": [APAP, CAF]},
    {"item_seq": "3", "name": "타이레놀정500밀리그람", "ingredients": [APAP]},
]


class FakeGraph(G.DrugGraph):
    def __init__(self):
        pass

    def _run(self, query, **params):
        if query == G.Q_SUB_DRUGS:
            return [d for d in DRUGS if d["item_seq"] in params["seqs"]]
        return []


def test_message_names_every_ingredient():
    assert G.duplicate_message("duplicate_ingredient", ["아세트아미노펜", "카페인"]) == \
        "아세트아미노펜·카페인이 중복됩니다. 함께 먹으면 과다 복용 위험이 있습니다."
    assert G.duplicate_message("current_duplicate", ["이부프로펜", "아세트아미노펜", "이부프로펜"]) == \
        "지금 복용 중인 약끼리 이부프로펜·아세트아미노펜이 중복됩니다. 1일 총 복용량을 확인하세요."
    assert G.duplicate_message("duplicate_ingredient", ["카페인무수물"]).startswith("카페인무수물이 ")
    assert G.duplicate_message("duplicate_ingredient", ["클로르페니라민말레산염"]).startswith("클로르페니라민말레산염이 ")
    assert G.duplicate_message("duplicate_ingredient", ["슈도에페드린"]).startswith("슈도에페드린이 ")
    assert G.duplicate_message("duplicate_ingredient", ["히드로탈시트"]).startswith("히드로탈시트가 ")


def test_candidate_rows_stay_per_ingredient_and_merge_for_display():
    rows = [r for r in FakeGraph().check_interactions(["1"], "2") if r["type"] == "duplicate_ingredient"]
    assert [r["candidate_code"] for r in rows] == ["110701", "124001"]        # 근거 문서 조회용 성분 코드는 그대로
    assert rows[0]["message"].startswith("아세트아미노펜이 중복됩니다")
    merged = G.merge_duplicates(rows)
    assert len(merged) == 1
    assert merged[0]["message"] == "아세트아미노펜·카페인무수물이 중복됩니다. 함께 먹으면 과다 복용 위험이 있습니다."


def test_current_duplicate_merges_per_drug_pair():
    rows = FakeGraph().check_current(["1", "2", "3"])
    merged = G.merge_duplicates(rows)
    by_pair = {(r["drug_a_seq"], r["drug_b_seq"]): r["message"] for r in merged}
    assert len(merged) == 3
    assert by_pair[("1", "2")] == "지금 복용 중인 약끼리 아세트아미노펜·카페인무수물이 중복됩니다. 1일 총 복용량을 확인하세요."
    assert by_pair[("1", "3")].startswith("지금 복용 중인 약끼리 아세트아미노펜이 중복됩니다")


def _finding(ingredient):
    return {"pair": [ingredient, "판콜"], "level": "caution", "severity": "moderate", "type": "duplicate_ingredient",
            "message": f"{ingredient}이 중복됩니다.", "source": "성분 비교 (식약처 허가정보 주성분)",
            "ingredient": ingredient}


def test_answer_has_one_duplicate_line_with_all_names():
    label = {"pair": ["와파린", "판콜"], "level": "caution", "severity": "high", "type": "label_caution",
             "message": "출혈 위험이 커질 수 있습니다.", "source": "식약처 허가정보"}
    findings = _merge_duplicate_findings([label, _finding("아세트아미노펜"), _finding("카페인무수물"),
                                          _finding("아세트아미노펜")])
    assert [f["type"] for f in findings] == ["label_caution", "duplicate_ingredient"]
    lines = _compose_drug_answer(main="판콜", current=["게보린"], risk_key="moderate", findings=findings,
                                 restrictions=[], conditional=[], allergy_flag=[], graph_unchecked=False,
                                 no_meds=False, no_conditions=False, age=None, products=[], evid=[])
    dup = [line for line in lines if "중복됩니다" in line]
    assert dup == ["- [병용 주의] 아세트아미노펜·카페인무수물이 중복됩니다. 함께 먹으면 과다 복용 위험이 있습니다. "
                   "(출처: 성분 비교 (식약처 허가정보 주성분))"]
