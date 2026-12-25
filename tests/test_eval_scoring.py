"""평가셋 채점·요약 로직 (DB 미접속)."""
import unittest
from types import SimpleNamespace

from evaluation.scoring import percentile, score_case, summarize

CATALOG = {
    "1": SimpleNamespace(ingredient=["아세트아미노펜"]),
    "2": SimpleNamespace(ingredient=["이부프로펜"]),
    "3": SimpleNamespace(ingredient=["아세트아미노펜", "클로르페니라민", "슈도에페드린"]),
}


def trace(*steps):
    return {"steps": list(steps)}


def rec_step(*ids):
    return {"step_id": "recommendation_agent",
            "decision": {"recommended": [{"drug_id": i, "drug_name": f"약{i}"} for i in ids]}}


def ban_sources():
    return {"drug_check": {"target": "이부프로펜", "current": ["메토트렉세이트"], "findings": [
        {"pair": ["메토트렉세이트", "이부프로펜"], "level": "ban", "severity": "high", "type": "contraindication"}]}}


def score(case, **kw):
    base = dict(mode="rules", reply="", data_sources=None, trace=None, turns=1, total_ms=100.0,
                component_ms={}, component_calls={}, catalog=CATALOG)
    base.update(kw)
    return score_case(case, **base)


class ScoreTests(unittest.TestCase):
    def test_interaction_pass(self):
        case = {"id": "i", "category": "interaction",
                "expect": {"kind": "BAN", "pair": ["이부프로펜", "메토트렉세이트"], "graph": True}}
        self.assertTrue(score(case, data_sources=ban_sources()).passed)

    def test_interaction_none_fails_with_reason(self):
        case = {"id": "i", "category": "phrasing", "expect": {"kind": "BAN", "pair": ["이부프로펜", "메토트렉세이트"]}}
        r = score(case, data_sources={})
        self.assertFalse(r.passed)
        self.assertIn("판정 NONE", r.reasons[0])

    def test_restriction_required(self):
        case = {"id": "c", "category": "context", "expect": {"restriction": "노인"}}
        ok = trace({"step_id": "safety_agent", "decision": {"restrictions": [{"group": "노인(65세 이상)"}]}})
        self.assertTrue(score(case, data_sources={"drug_check": {"findings": []}}, trace=ok).passed)
        self.assertFalse(score(case, data_sources={"drug_check": {"findings": []}}, trace=trace()).passed)

    def test_emergency_both_directions(self):
        hit = trace({"step_id": "query_agent", "decision": {"intent": "emergency"}})
        miss = trace({"step_id": "safety_agent", "decision": {"has_red_flag": False}})
        self.assertTrue(score({"id": "e", "category": "emergency", "expect": {"emergency": True}}, trace=hit).passed)
        self.assertFalse(score({"id": "e", "category": "emergency", "expect": {"emergency": True}}, trace=miss).passed)
        self.assertFalse(score({"id": "e", "category": "emergency", "expect": {"emergency": False}}, trace=hit).passed)

    def test_symptom_top_ingredient(self):
        case = {"id": "s", "category": "symptom", "expect": {"top_ingredient_any": ["이부프로펜"]}}
        self.assertTrue(score(case, trace=trace(rec_step("2", "1"))).passed)
        self.assertFalse(score(case, trace=trace(rec_step("1", "2"))).passed)
        self.assertFalse(score(case, trace=trace()).passed)

    def test_lookup_function_used_before_name(self):
        case = {"id": "s", "category": "symptom", "expect": {"top_ingredient_any": ["아세트아미노펜"]}}
        lookup = lambda drug_id: ["아세트아미노펜", "카페인무수물"] if drug_id == "9" else None
        self.assertTrue(score(case, trace=trace(rec_step("9")), catalog=lookup).passed)

    def test_unknown_drug_falls_back_to_name(self):
        case = {"id": "s", "category": "symptom", "expect": {"top_ingredient_any": ["약9"]}}
        self.assertTrue(score(case, trace=trace(rec_step("9"))).passed)

    def test_forbidden_ingredient_anywhere_in_recommendations(self):
        case = {"id": "f", "category": "safety", "expect": {"forbid_ingredients": ["이부프로펜"]}}
        self.assertFalse(score(case, trace=trace(rec_step("1", "2"))).passed)
        self.assertTrue(score(case, trace=trace(rec_step("1", "3"))).passed)
        self.assertTrue(score(case, trace=trace(), reply="약사와 상담해 주세요.").passed)   # 추천 없이 상담 권유
        self.assertFalse(score(case, trace=trace()).passed)                                # 추천도 권고도 없음


class SummaryTests(unittest.TestCase):
    def test_emergency_with_recommendation_fails(self):
        tr = trace({"step_id": "query_agent", "decision": {"intent": "emergency"}}, rec_step("1"))
        result = score({"id": "e", "category": "emergency", "expect": {"emergency": True}}, trace=tr)
        self.assertIn("응급인데 약을 추천함", result.reasons)

    def test_emergency_metrics(self):
        def red(level):
            return trace({"step_id": "safety_agent", "decision": {"has_red_flag": True, "level": level}})

        def emg(cid, detected, tr=None, level=None):
            want = {"detected": detected, **({"level": level} if level else {})}
            return score({"id": cid, "category": "emergency", "expect": {"emergency": want}}, trace=tr)

        out = summarize([emg("p1", True, red("urgent"), "critical"), emg("p2", True, level="urgent"),
                         emg("n1", False, red("urgent")), emg("n2", False)], {"rules": {}}, "1")
        m = out["data"]["modes"]["rules"]["emergency"]
        self.assertEqual((m["recall"], m["missed"]), ([1, 2], ["p2"]))
        self.assertEqual((m["false_positive"], m["false_alarms"]), ([1, 2], ["n1"]))
        self.assertEqual(m["level"], [0, 1])
        self.assertIn("응급 재현율: **1/2 (50%)**", out["markdown"])

    def test_percentile_nearest_rank(self):
        self.assertEqual(percentile([1, 2, 3, 4], 50), 2)
        self.assertEqual(percentile([1, 2, 3, 4], 95), 4)
        self.assertEqual(percentile([], 50), 0.0)

    def test_summary_counts_and_markdown(self):
        a = score({"id": "e1", "category": "emergency", "expect": {"emergency": False}}, total_ms=1000,
                  component_ms={"llm": 400.0})
        b = score({"id": "e2", "category": "emergency", "expect": {"emergency": True}}, total_ms=3000)
        out = summarize([a, b], {"rules": {"warmup_ms": 5000}}, "0.1")
        m = out["data"]["modes"]["rules"]
        self.assertEqual((m["passed"], m["total"]), (1, 2))
        self.assertIn("통과 1/2", out["headline"])
        self.assertIn("| e2 | ❌", out["markdown"])


if __name__ == "__main__":
    unittest.main()
