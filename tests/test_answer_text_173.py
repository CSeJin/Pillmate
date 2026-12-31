"""#173 답변 문장 정리: 추천 주의, 임부 DUR 사유, 임신부 노인 참고, 금기로 답한 물어본 약."""
import unittest
from types import SimpleNamespace

from agents.conversation.caution_text import caution_display
from agents.conversation.conversation_formatter import replaced_notice
from agents.conversation.followup import banned_target, with_discussed_drugs
from agents.conversation.response_payload import recommendation_payload
from agents.conversation.service_agents import split_restrictions
from agents.core.models import UserInput
from agents.integrations.de_import import load_de_module

IBU = ("(경구, 주사) / 임부에 대한 안전성 미확립. / 임신 말기에 투여시 태아의 동맥관조기폐쇄 가능성. / "
       "임신 약 20주 이후 비스테로이드성 소염제의 사용은 태아의 신기능 이상을 일으켜 양수 과소증 유발 가능 및 "
       "경우에 따라 신생아 신장애 발생 가능(외용) / 임신 후반기 투여 시 출산 지연, 출산 시 실혈, 신생아 출혈, "
       "태아의 심폐독성(동맥관 조기폐쇄를 수반하는 폐고혈압), 신기능 저하로 양수과소증을 수반하는 신부전 발생 가능")
LABEL = ("1. 다음 환자에는 투여하지 말 것 1) 이 약에 과민증 환자 2) 소화성궤양 환자 "
         "2. 신중히 투여할 것 1) 고령자는 소량부터 투여를 시작한다 2) 와파린 등 항응고제를 투여 중인 환자는 출혈 위험이 증가할 수 있다 "
         + "3) 기타 일반적 주의 " * 80)


def drug(**kw):
    base = dict(easy_caution="", label_caution="", warnings="")
    return SimpleNamespace(**{**base, **kw})


class CautionDisplayTests(unittest.TestCase):
    def test_profile_clauses_only(self):
        d = drug(easy_caution="위장 장애가 있으면 의사와 상의하세요.", label_caution=LABEL)
        text = caution_display(d, UserInput(symptoms=[], age=72, current_drug_names=["와파린"]))
        self.assertIn("위장 장애", text)
        self.assertIn("[고령자] 1) 고령자는 소량부터", text)
        self.assertIn("[와파린]", text)
        self.assertNotIn("기타 일반적 주의", text)
        self.assertLess(len(text), 500)

    def test_skip_topic_already_in_easy_and_bare_items(self):
        # 수동 확인: 뇌선 — e약은요에 '고령자'가 이미 있는데 '[고령자] 5) 고령자'가 붙었다
        label = "1. 다음 환자는 의사와 상의할 것 1) 간장질환 2) 신장질환 5) 고령자 6) 임부"
        d = drug(easy_caution="고령자, 임부는 의사 또는 약사와 상의하십시오.", label_caution=label)
        self.assertEqual(caution_display(d, UserInput(symptoms=[], age=72)), d.easy_caution)
        d = drug(easy_caution="졸음이 올 수 있습니다.", label_caution=label)
        self.assertEqual(caution_display(d, UserInput(symptoms=[], age=72)), d.easy_caution)

    def test_no_profile_easy_only(self):
        d = drug(easy_caution="졸음이 올 수 있습니다.", label_caution=LABEL)
        self.assertEqual(caution_display(d, UserInput(symptoms=[])), "졸음이 올 수 있습니다.")

    def test_legacy_warnings_cut(self):
        d = drug(warnings="가나다라 다음과 같습니다. " * 100)
        self.assertLessEqual(len(caution_display(d, None)), 600)


class DurReasonTests(unittest.TestCase):
    def setUp(self):
        self.g = load_de_module("graph_tools")

    def test_oral_product_gets_oral_part_short(self):
        short, full = self.g.dur_reason(IBU, "부루펜정200밀리그램")
        self.assertEqual(short, "임부에 대한 안전성 미확립. 임신 말기에 투여시 태아의 동맥관조기폐쇄 가능성.")
        self.assertNotIn("출산 지연", full)
        self.assertNotIn("(경구", full)
        self.assertNotIn(" / ", full)

    def test_external_product_gets_external_part(self):
        short, full = self.g.dur_reason(IBU, "이부프로펜겔")
        self.assertTrue(full.startswith("임신 후반기 투여 시 출산 지연"))
        self.assertNotIn("동맥관조기폐쇄 가능성.", full)

    def test_no_route_marks_and_quotes(self):
        short, full = self.g.dur_reason('"임부에 대한 안전성 미확립. 임신 후기에 투여시 위험. 동물실험에서 독성 발생 보고."', "x")
        self.assertFalse(full.startswith('"'))
        self.assertTrue(full.startswith("임부에 대한"))


class PregnantElderlyTests(unittest.TestCase):
    def test_pregnant_drops_elderly_conditional(self):
        rows = [{"code": "ELDERLY", "applies": None, "message": "노인 주의"},
                {"code": "PREGNANT", "applies": None, "level": "ban", "message": "임부 금기"}]
        confirmed, conditional = split_restrictions(rows, None, ["임신 중"])
        self.assertEqual([r["code"] for r in confirmed], ["PREGNANT"])
        self.assertEqual(conditional, [])

    def test_not_pregnant_keeps_elderly_conditional(self):
        rows = [{"code": "ELDERLY", "applies": None, "message": "노인 주의"}]
        self.assertEqual(len(split_restrictions(rows, None, [])[1]), 1)


class BannedTargetTests(unittest.TestCase):
    LAST = {"target": "타이레놀", "current": [], "verdict": "ban"}

    def test_banned_not_discussed(self):
        ui = UserInput(symptoms=["발열"], age=7)
        review, added = with_discussed_drugs(ui, self.LAST)
        self.assertEqual(added, [])
        self.assertEqual(banned_target(self.LAST), "타이레놀")
        self.assertIn("앞에서 확인한 타이레놀은(는) 드시지 않는 것으로 보고, 대신", replaced_notice("타이레놀"))

    def test_caution_still_discussed(self):
        last = {**self.LAST, "verdict": "high"}
        self.assertIsNone(banned_target(last))
        self.assertEqual(with_discussed_drugs(UserInput(symptoms=[]), last)[1], ["타이레놀"])

    def test_payload_fields(self):
        item = SimpleNamespace(retrieval=SimpleNamespace(drug=SimpleNamespace(drug_id="1", name_ko="어린이약",
                               ingredient=["아세트아미노펜"], indications="", dosage="", easy_caution="", label_caution="",
                               warnings=""), matched_symptoms=[]), risk_level="low", caution_causes=[], discussed_overlap=[])
        result = SimpleNamespace(is_emergency=False, decision=SimpleNamespace(recommended=[item]),
                                 user_input=UserInput(symptoms=["발열"], age=7))
        out = recommendation_payload(result, replaced="타이레놀")
        self.assertEqual(out["replaced_drug"], "타이레놀")
        self.assertIn("대신", out["replaced_notice"])
        self.assertEqual(out["discussed_drugs"], [])


if __name__ == "__main__":
    unittest.main()
