"""서비스는 drugs.json을 읽지 않는다 (#24-4). 약 제품·성분은 Neo4j, 문서는 PostgreSQL에서 가져온다."""
import unittest
from unittest.mock import patch

from agents.core.config import load_config
from agents.integrations.graph_client import MockGraphClient
from agents.integrations.vector_client import MockVectorClient
from agents.conversation.service_agents import _de_products


class NoCatalogTests(unittest.TestCase):
    def test_chat_has_no_catalog(self):
        from agents.conversation.chat_service import create_chat

        bundle, _ = create_chat(load_config())
        self.assertEqual(bundle.agent.drugs, [])

    def test_products_from_graph(self):
        rows = [{"item_seq": "1", "name": "이부프로펜주사액", "is_otc": False, "is_active": True},
                {"item_seq": "2", "name": "부루펜정200밀리그램", "is_otc": True, "is_active": True},
                {"item_seq": "3", "name": "단종된이부프로펜정", "is_otc": True, "is_active": False}]
        graph = MockGraphClient(find_drug_fn=lambda q, limit: rows, status_map={"3": "UNKNOWN"})
        vector = MockVectorClient()
        vector.infos = {"2": {"sections": {"usage": "1회 1정", "caution": "위장출혈 주의"}}}
        with patch("agents.integrations.factory.create_graph_client", lambda cfg: graph), \
                patch("agents.integrations.factory.create_vector_client", lambda cfg: vector):
            products = _de_products(load_config(), "이부프로펜")
        self.assertEqual([p.drug_id for p in products], ["2", "1"])     # 유효 일반의약품 먼저, 성분 없는 제품 제외
        self.assertEqual((products[0].dosage, products[0].warnings), ("1회 1정", "위장출혈 주의"))

    def test_graph_disabled_no_products(self):
        from dataclasses import replace

        self.assertEqual(_de_products(replace(load_config(), use_de_graph=False), "이부프로펜"), [])


if __name__ == "__main__":
    unittest.main()
