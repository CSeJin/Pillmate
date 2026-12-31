"""프로필 복용약과 채팅에서 말한 약이 같은 제품이면 하나로 (#174 데모: '와파린, 와파린나트륨' · 출처 3번)."""
import unittest

from agents.conversation.service_agents import _dedupe_by_product
from agents.core.models import UserInput
from tests.test_label_interactions import WARFARIN_SEQ, FakeNeo4j, _Base


class KoupharinGraph(FakeNeo4j):
    def _find(self, query, limit):
        if "쿠파린" in query:
            return [{"item_seq": WARFARIN_SEQ, "name": "쿠파린정2밀리그램(와파린나트륨)"}]
        return super()._find(query, limit)


class ProfileMedDedupeTests(_Base, unittest.TestCase):
    def ask(self, text, meds):
        from unittest.mock import patch
        from agents.conversation.service_agents import handle_drug_check
        from agents.conversation.service_router import route_message
        from agents.core.config import load_config
        route = route_message(text, lexicon=self.lexicon)
        ui = UserInput(symptoms=[], age=73, current_drug_names=meds)
        with patch("agents.integrations.factory.create_graph_client", lambda cfg: KoupharinGraph(self.drugs)):
            return handle_drug_check(text, route, ui, self.drugs, self.lexicon, config=load_config())

    def test_profile_product_and_stated_name_merge(self):
        res = self.ask("와파린 먹고 있어요. 이부프로펜 먹어도 돼요?", ["쿠파린정2밀리그램(와파린나트륨)"])
        head = res.message.split("\n")[0]
        self.assertNotIn("와파린나트륨", head)
        self.assertNotIn("쿠파린", head)
        self.assertIn("와파린", head)
        current = [p for p in res.data_sources["drug_check"]["cited_products"] if p["role"] == "current"]
        self.assertEqual([p["item_seq"] for p in current], [WARFARIN_SEQ])

    def test_profile_only_uses_product_name_once(self):
        res = self.ask("이부프로펜 먹어도 돼요?", ["쿠파린정2밀리그램(와파린나트륨)"])
        self.assertNotIn("와파린나트륨과", res.message.split("\n")[0])
        current = [p for p in res.data_sources["drug_check"]["cited_products"] if p["role"] == "current"]
        self.assertEqual(len(current), 1)

    def test_dedupe_keeps_unmapped_names(self):
        names, rows = _dedupe_by_product(
            ["와파린", "쿠파린", "모르는약"],
            [{"item_seq": "1", "name": "A", "query": "와파린"}, {"item_seq": "1", "name": "A", "query": "쿠파린"}])
        self.assertEqual(names, ["와파린", "모르는약"])
        self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
