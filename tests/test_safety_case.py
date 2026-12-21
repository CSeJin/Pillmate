"""회귀 테스트 판정 추출 (data_sources → Verdict). DB 미접속."""
import unittest

from tests.regression.safety_case import verdict_from


def _sources(*findings, target="메토트렉세이트", current=("이부프로펜",), interaction_only=False):
    return {"drug_check": {"target": target, "current": list(current), "risk_level": "x", "findings": list(findings),
                           "interaction_only": interaction_only}}


BAN = {"pair": ["이부프로펜", "메토트렉세이트"], "level": "ban", "severity": "high", "type": "contraindication"}
CAUTION_MID = {"pair": ["와파린", "아세트아미노펜"], "level": "caution", "severity": "moderate", "type": "label_caution"}
CAUTION_HIGH = {"pair": ["와파린", "이부프로펜"], "level": "caution", "severity": "high", "type": "label_caution"}
CATALOG_BAN = {"pair": ["이부프로펜", "메토트렉세이트"], "level": "ban", "severity": "high", "type": "dur"}


class VerdictTests(unittest.TestCase):
    def test_no_drug_check_is_none(self):
        v = verdict_from({}, "어떤 증상이 있으신가요?")
        self.assertEqual(v.kind, "NONE")
        self.assertIn("어떤 증상", v.describe())

    def test_ban_wins_over_caution(self):
        v = verdict_from(_sources(CAUTION_MID, BAN), "")
        self.assertEqual((v.kind, v.severity), ("BAN", "high"))
        self.assertTrue(v.has_pair("이부프로펜", "메토트렉세이트"))
        self.assertTrue(v.from_graph)

    def test_caution_takes_highest_severity(self):
        self.assertEqual(verdict_from(_sources(CAUTION_MID), "").severity, "moderate")
        self.assertEqual(verdict_from(_sources(CAUTION_MID, CAUTION_HIGH), "").severity, "high")

    def test_no_findings_is_ok(self):
        self.assertEqual(verdict_from(_sources(), "").kind, "OK")

    def test_catalog_only_ban_is_not_graph(self):
        v = verdict_from(_sources(CATALOG_BAN), "")
        self.assertEqual(v.kind, "BAN")
        self.assertFalse(v.from_graph)

    def test_layout_from_interaction_only(self):
        self.assertEqual(verdict_from(_sources(BAN), "").layout, "drug_check")
        self.assertEqual(verdict_from(_sources(BAN, interaction_only=True), "").layout, "interaction_table")
        self.assertIsNone(verdict_from({}, "").layout)

    def test_has_pair_needs_both_names(self):
        v = verdict_from(_sources(CAUTION_MID), "")
        self.assertTrue(v.has_pair("와파린", "아세트아미노펜"))
        self.assertFalse(v.has_pair("와파린", "이부프로펜"))


if __name__ == "__main__":
    unittest.main()
