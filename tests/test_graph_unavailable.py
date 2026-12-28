"""그래프(Neo4j)에 접속하지 못하면 '확인 불가'로 답하고 카탈로그(drugs.json)로 판정하지 않는다 (#24-2)."""
import unittest
from unittest.mock import patch

from agents.conversation import service_agents
from tests.regression.safety_case import verdict_from

ENV = {"USE_LLM": "false", "USE_LLM_ORCHESTRATOR": "false", "USE_DE_VECTOR": "false",
       "SERVICE_VECTOR_SEARCH": "false"}
FAILED = ("failed", [], [], "Graph DB 조회 실패: connection refused", [], None)


def ask(text):
    from agents.conversation.chat_service import create_chat, send_message
    from agents.core.config import load_config

    bundle, _ = create_chat(load_config())
    _, reply, _, sources, _ = send_message(bundle, text)
    return reply, sources


@patch.dict("os.environ", ENV)
class GraphDownDrugCheckTests(unittest.TestCase):
    def test_catalog_ban_not_used_when_graph_down(self):
        # 이부프로펜+메토트렉세이트는 drugs.json에도 병용금기로 있다. 그래프가 죽으면 그걸로 BAN을 내면 안 된다
        with patch.object(service_agents, "_graph_check", return_value=FAILED):
            reply, sources = ask("이부프로펜이랑 메토트렉세이트 같이 먹어도 돼?")
        check = sources["drug_check"]
        self.assertFalse(check["verdict_available"])
        self.assertEqual(check["risk_level"], "unknown")
        self.assertEqual([f for f in check["findings"] if f.get("type") == "dur"], [])
        self.assertEqual(verdict_from(sources, reply).kind, "UNKNOWN")
        self.assertIn("확인하지 못했습니다", reply)
        self.assertNotIn("매핑 실패", reply)          # 연결 실패를 매핑 실패로 적지 않는다

    def test_single_drug_with_current_med_is_unknown(self):
        with patch.object(service_agents, "_graph_check", return_value=FAILED):
            reply, sources = ask("메토트렉세이트 먹는데 이부프로펜 먹어도 돼?")
        self.assertEqual(verdict_from(sources, reply).kind, "UNKNOWN")
        self.assertNotIn("특별한 상호작용이나 금기는 확인되지 않았습니다", reply)

    def test_no_current_med_still_answers(self):
        # 복용약이 없으면 조합 판정 대상이 없으므로 '확인 불가'가 아니다
        with patch.object(service_agents, "_graph_check", return_value=FAILED):
            _, sources = ask("타이레놀 먹어도 돼?")
        self.assertTrue(sources["drug_check"]["verdict_available"])


class RecommendationMessageTests(unittest.TestCase):
    def test_unavailable_message(self):
        from types import SimpleNamespace
        from agents.conversation.conversation_formatter import format_recommendation_message
        from agents.integrations.types import DataBackend, DataProvenance
        from agents.core.models import UserInput

        prov = DataProvenance()
        prov.safety = DataBackend.UNAVAILABLE
        result = SimpleNamespace(is_emergency=False, decision=SimpleNamespace(recommended=[]),
                                 user_input=UserInput(symptoms=["두통"]), data_provenance=prov)
        self.assertIn("확인할 수 없어요", format_recommendation_message(result))
        prov.safety = DataBackend.NEO4J
        self.assertIn("찾기 어려워요", format_recommendation_message(result))


if __name__ == "__main__":
    unittest.main()
