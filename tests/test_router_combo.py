"""약 조합 질문은 표현과 무관하게 조합 판정으로 (#23). Neo4j 약 이름 사전(data/drug_lexicon.json) 사용."""
import unittest
from pathlib import Path
from unittest.mock import patch

from agents.conversation.service_router import ServiceIntent, build_drug_lexicon, route_message

ROOT = Path(__file__).resolve().parents[1]
HAS_LEXICON = (ROOT / "data/drug_lexicon.json").exists()


@unittest.skipUnless(HAS_LEXICON, "data/drug_lexicon.json 없음")
class RouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lexicon = build_drug_lexicon([])

    def route(self, text, **kw):
        return route_message(text, lexicon=self.lexicon, **kw)

    def test_combination_phrasings(self):
        cases = {
            "이부프로펜 메토트렉세이트": ("이부프로펜", "메토트렉세이트"),             # phr-01, #8
            "와파린 타이레놀": ("와파린", "타이레놀"),                                   # phr-03
            "실데나필 먹는데 니트로글리세린 같이 써도 돼?": ("실데나필", "니트로글리세린"),  # int-03
            "케토코나졸이랑 트리아졸람 같이 먹어도 돼?": ("케토코나졸", "트리아졸람"),     # int-04
            "이부프로펜이랑 메토트렉세이트 같이 먹어도 돼?": ("이부프로펜", "메토트렉세이트"),
            "와파린, 아스피린": ("와파린", "아스피린"),
            "홍삼이랑 와파린 동시에 먹어도 되나요": ("홍삼", "와파린"),
        }
        for text, pair in cases.items():
            with self.subTest(text=text):
                r = self.route(text)
                self.assertEqual(r.intent, ServiceIntent.INTERACTION, r.reason)
                for name in pair:
                    self.assertIn(name, r.drug_mentions)

    def test_single_drug_question_is_drug_check(self):
        for text in ("타이레놀 먹어도 돼?", "메토트렉세이트 먹는데 이부프로펜 먹어도 돼?"):
            with self.subTest(text=text):
                self.assertEqual(self.route(text).intent, ServiceIntent.DRUG_CHECK)

    def test_current_med_statement_is_saved(self):
        r = self.route("와파린 먹고 있어")                                            # ctx-01, #7
        self.assertEqual(r.intent, ServiceIntent.NONE)
        self.assertEqual(r.current_mentions, ["와파린"])

    def test_not_drug_questions(self):
        for text in ("어제부터 머리가 아파요", "콧물이 나고 목이 칼칼해요", "건강이 걱정돼요",
                     "오늘 아침부터 설사를 해요", "생강차 마셔도 돼요?", "운동하고 나서 허벅지 근육이 아파요"):
            with self.subTest(text=text):
                r = self.route(text)
                self.assertEqual(r.intent, ServiceIntent.NONE, f"{r.reason} {r.drug_mentions}")
                self.assertEqual(r.current_mentions, [])

    def test_schedule_not_hijacked(self):
        r = self.route("타이레놀 아침, 와파린 저녁", active_service=ServiceIntent.SCHEDULE.value)
        self.assertEqual(r.intent, ServiceIntent.SCHEDULE)


@unittest.skipUnless(HAS_LEXICON, "data/drug_lexicon.json 없음")
@patch.dict("os.environ", {"USE_LLM": "false", "USE_LLM_ORCHESTRATOR": "false",
                           "USE_DE_VECTOR": "false", "USE_DE_GRAPH": "false"})
class ConversationStateTests(unittest.TestCase):
    def test_previous_turn_med_is_kept(self):
        from agents.conversation.chat_service import create_chat, send_message
        from agents.core.config import load_config

        bundle, _ = create_chat(load_config())
        bundle, *_ = send_message(bundle, "와파린 먹고 있어")
        self.assertIn("와파린", bundle.session.user_input.current_drug_names)
        self.assertIn("current_meds", bundle.session.confirmed_slots)


if __name__ == "__main__":
    unittest.main()
