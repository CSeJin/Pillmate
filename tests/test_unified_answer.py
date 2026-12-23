"""약 확인 답변 형식 통일 (#25): 표현과 무관하게 같은 형식, 위험도 표기, 조건부 환자군 제한, 항목 경계 자르기."""
import unittest
from unittest.mock import patch

from agents.config import load_config
from agents.integrations.types import AssessOutcome, DataBackend
from agents.models import UserInput
from agents.service_agents import RISK_LABEL, clause_with, handle_drug_check, split_restrictions
from agents.service_router import route_message
from tests.test_label_interactions import FakeNeo4j, _Base

ELDERLY = {"type": "restriction", "group": "ELDERLY", "group_name": "노인", "level": "caution",
           "message": "노인에게 주의가 필요한 성분입니다 (식약처 노인주의).", "source": "식약처 DUR 성분정보"}


class AgeUnknownGraph(FakeNeo4j):
    """실제 그래프처럼 나이를 모르면 노인 주의를 applies 없이 돌려준다."""

    def assess(self, current, candidate, *, age=None, pregnant=False, with_graph=False):
        out = super().assess(current, candidate, age=age, pregnant=pregnant)
        findings = [f for f in out.payload["findings"] if f.get("group") != "ELDERLY"]
        if self._is_ibu(candidate):
            findings.append(dict(ELDERLY, applies=True if age and age >= 65 else None))
        return AssessOutcome(ok=True, backend=DataBackend.MOCK, attempted_neo4j=True,
                             payload={"verdict": out.payload["verdict"], "findings": findings, "notes": []})


class UnifiedAnswerTests(_Base, unittest.TestCase):
    def ask(self, text, user=None, graph_cls=FakeNeo4j):
        route = route_message(text, lexicon=self.lexicon)
        only = route.intent.value in ("drug_interaction", "interaction_graph")
        with patch("agents.integrations.factory.create_graph_client", lambda cfg: graph_cls(self.drugs)):
            return handle_drug_check(text, route, user or UserInput(symptoms=[]), self.drugs, self.lexicon,
                                     config=load_config(), interaction_only=only)

    def test_same_layout_for_all_phrasings(self):
        for text in ("이부프로펜 메토트렉세이트", "메토트렉세이트 먹는데 이부프로펜 먹어도 돼?",
                     "이부프로펜이랑 메토트렉세이트 같이 먹어도 돼?"):
            with self.subTest(text=text):
                res = self.ask(text)
                dc = res.data_sources["drug_check"]
                self.assertEqual((dc["layout"], dc["risk_label"]), ("verdict", "금기"))
                self.assertIn("(위험도: 금기)", res.message.split("\n")[0])
                for section in ("**판단 근거**", "**대신 이렇게 하세요**", "**출처**"):
                    self.assertIn(section, res.message)
                self.assertNotIn("| 대상 약물 |", res.message)

    def test_elderly_only_when_age_known(self):
        res = self.ask("와파린 먹는데 이부프로펜 먹어도 돼?", graph_cls=AgeUnknownGraph)
        reasons = res.message.split("**판단 근거**")[1].split("**대신")[0]
        self.assertNotIn("노인", reasons)
        self.assertIn("65세 이상이라면", res.message)

        res = self.ask("와파린 먹는데 이부프로펜 먹어도 돼?", user=UserInput(symptoms=[], age=72), graph_cls=AgeUnknownGraph)
        reasons = res.message.split("**판단 근거**")[1].split("**대신")[0]
        self.assertIn("[노인]", reasons)
        self.assertNotIn("65세 이상이라면", res.message)

    def test_stated_current_only(self):
        self.assertEqual(self.ask("이부프로펜이랑 메토트렉세이트 같이 먹어도 돼?").data_sources["drug_check"]["current_stated"], [])
        self.assertEqual(self.ask("와파린 먹는데 이부프로펜 먹어도 돼?").data_sources["drug_check"]["current_stated"], ["와파린"])

    def test_no_interaction_wording(self):
        res = self.ask("타이레놀 먹어도 돼?")
        self.assertEqual(res.data_sources["drug_check"]["risk_label"], "OK")
        self.assertIn("(위험도: OK)", res.message)


class HelperTests(unittest.TestCase):
    def test_risk_labels(self):
        self.assertEqual(list(RISK_LABEL.values()), ["금기", "높음", "보통", "확인 불가", "OK"])

    def test_split_restrictions(self):
        r = [dict(ELDERLY, code="ELDERLY", applies=None), {"code": "PREGNANT", "applies": None, "message": "m"}]
        self.assertEqual([len(x) for x in split_restrictions(r, None, [])], [0, 2])
        self.assertEqual([len(x) for x in split_restrictions(r, 70, ["임신 12주"])], [2, 0])

    def test_clause_with_item_boundary(self):
        text = ("다음 환자에는 투여하지 말 것. 1) 이 약에 과민증 환자 2) 쿠마린계 항응혈제(와파린 등)와 병용투여 시 "
                "그 작용을 증강시킬 수 있다. 3) 선택적 세로토닌 재흡수 억제제")
        self.assertEqual(clause_with(text, "와파린"), "2) 쿠마린계 항응혈제(와파린 등)와 병용투여 시 그 작용을 증강시킬 수 있다.")


if __name__ == "__main__":
    unittest.main()


class HeadlineTests(_Base, unittest.TestCase):
    def test_only_pair_drugs_in_headline(self):
        # 앞 대화에서 와파린 복용을 말한 뒤 "이부프로펜 메토트렉세이트" → 병용금기 문장에 와파린을 넣지 않는다
        route = route_message("이부프로펜 메토트렉세이트", lexicon=self.lexicon)
        ui = UserInput(symptoms=[], current_drug_names=["와파린"])
        with patch("agents.integrations.factory.create_graph_client", lambda cfg: FakeNeo4j(self.drugs)):
            res = handle_drug_check("이부프로펜 메토트렉세이트", route, ui, self.drugs, self.lexicon,
                                    config=load_config(), interaction_only=True)
        head = res.message.split("\n")[0]
        self.assertIn("병용금기", head)
        self.assertNotIn("와파린", head)
