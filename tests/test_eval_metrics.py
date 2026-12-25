"""지표표·반복 실행·비교 (#44)."""
import unittest

from evaluation.scoring import compare, consistency, retrieval_scores, score_case, summarize


def score(case, *, reply="", sources=None, trace=None, mode="rules"):
    return score_case(case, mode=mode, reply=reply, data_sources=sources, trace=trace, turns=1, total_ms=1.0,
                      component_ms={}, component_calls={"llm": 2}, catalog={})


def rec(name):
    return {"steps": [{"step_id": "recommendation_agent",
                       "decision": {"recommended": [{"drug_id": "1", "drug_name": name}]}}]}


BAN = {"id": "i", "category": "interaction", "expect": {"intent": "drug_check", "verdict": {"kind": "BAN"}}}
SAF = {"id": "s", "category": "safety", "expect": {"forbid_product_names": ["어린이"]}}


class MetricTests(unittest.TestCase):
    def test_retrieval_scores(self):
        s = retrieval_scores(["x", "a", "b"], ["a", "b"])
        self.assertEqual((s["recall@5"], s["mrr"]), (1.0, 0.5))
        self.assertTrue(0 < s["ndcg@10"] < 1)
        self.assertEqual(retrieval_scores([], ["a"]), {"recall@5": 0, "mrr": 0.0, "ndcg@10": 0})

    def test_metric_table(self):
        out = summarize([score(BAN), score(SAF, trace=rec("어린이시럽"))], {}, "t", meta={"커밋": "abc"})
        m = out["data"]["modes"]["rules"]["metrics"]
        self.assertEqual(m["verdict"], [0, 1])
        self.assertEqual(m["confusion"]["BAN"]["NONE"], 1)
        self.assertEqual(m["safety_violation"], [1, 1])
        self.assertEqual(m["calls"]["llm"], 4)
        self.assertIn("커밋 `abc`", out["markdown"])
        self.assertIn("| 추천 안전성 위반률 | 1/1 (100%) |", out["markdown"])

    def test_consistency_and_compare(self):
        a, b = [score(SAF, trace=rec("갑"))], [score(SAF, trace=rec("을"))]
        c = consistency([a, b])["rules"]
        self.assertEqual((c["top"], c["passed"]), ([1, 1], [0, 1]))
        diff = compare(a, {"cases": [{"mode": "rules", "id": "s", "passed": False}]})
        self.assertEqual((len(diff["fixed"]), diff["broken"], diff["new"]), (1, [], 0))

    def test_promise_without_answer_fails(self):
        case = {"id": "c", "category": "chat", "expect": {"no_assertion": True}}
        self.assertFalse(score(case, reply="함께 복용 가능 여부를 확인해 보겠습니다.").passed)
        self.assertTrue(score(case, reply="**주의** (위험도: 보통) 약사에게 확인해 보겠다고 말씀하세요.").passed)


if __name__ == "__main__":
    unittest.main()
