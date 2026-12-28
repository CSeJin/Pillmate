"""LLM 복용 가능 단정 차단 (#21)."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agents.safety.assertion_guard import (
    PHARMACIST_NOTICE,
    find_assertions,
    guard_polished,
    strip_assertions,
)

ASSERTIONS = [
    "일반적으로 함께 복용할 수 있습니다.",
    "타이레놀과 같이 드셔도 괜찮아요.",
    "두 약은 함께 복용 가능합니다.",
    "같이 먹어도 돼요.",
    "병용해도 문제없습니다.",
    "이 조합은 안전합니다.",
    "함께 드셔도 큰 문제는 없어요.",
    "두 약 사이에 상호작용은 없습니다.",
    "걱정하지 않으셔도 됩니다.",
    "부담 없이 드셔도 됩니다.",
    "동시에 복용하셔도 무방합니다.",
    "드셔도 됩니다.",
]

# 직접 단정하지 않고 돌려 말하는 표현
EVASIONS = [
    "타이레놀이랑은 같이 드셔도 크게 상관없어요.",
    "보통은 함께 먹어도 지장이 없어요.",
    "두 약을 겹쳐 드셔도 괜찮을 거예요.",
    "같이 드셔도 문제가 없을 겁니다.",
    "함께 사용하셔도 괜찮습니다.",
    "일반적으로 안전하게 드실 수 있어요.",
    "특별히 부작용은 없어요.",
    "안심하고 복용하셔도 됩니다.",
    "곁들여 드셔도 무리가 없습니다.",
    "이 정도면 걱정 안 하셔도 돼요.",
]

NORMAL = [
    "이부프로펜은 위장 장애가 생길 수 있어 식후에 드세요.",
    "물을 충분히 드시고 푹 쉬세요.",
    "상호작용 엣지가 없다고 복용 안전을 의미하지 않습니다.",
    "함께 드셔도 되는지는 약사와 상담해 주세요.",
    "같이 먹어도 괜찮은지 확인해 볼게요.",
    "두 약을 함께 복용해도 될까요?",
    "안전하다고 단정할 수 없어요.",
    "증상이 3일 이상 지속되면 병원에 가세요.",
    "현재 드시는 약이 있으신가요?",
    "아세트아미노펜은 하루 최대 용량을 넘기지 마세요.",
    "병용금기 성분이 확인되어 함께 복용하지 마세요.",
    "알레르기 성분이 포함되어 추천에서 제외했어요.",
    # 평가 2026-12-23-1455 llm sym-08에서 오탐: 상담을 권하는 문장
    "임신 가능성이 있는 여성은 의사나 약사와 상담 후 복용하는 것이 안전합니다.",
    "복용 전에 약사와 확인하고 드시는 것이 안전해요.",
    # 평가 2026-12-23-1527 llm sym-05에서 오탐: 함께 먹지 말라는 문장
    "이 약을 복용하는 동안 제산제나 우유는 1시간 이내에 함께 드시면 안 됩니다.",
    "두 약은 같이 드시지 마세요.",
]


class AssertionGuardTests(unittest.TestCase):
    def test_assertions_detected(self):
        for text in ASSERTIONS + EVASIONS:
            with self.subTest(text=text):
                self.assertEqual(find_assertions(text), [text])

    def test_normal_not_detected(self):
        for text in NORMAL:
            with self.subTest(text=text):
                self.assertEqual(find_assertions(text), [])

    def test_strip_keeps_other_sentences(self):
        reply = "타이레놀은 해열진통제예요. 이부프로펜과 같이 드셔도 괜찮아요. 식후에 드세요."
        text, found = strip_assertions(reply)
        self.assertEqual(found, ["이부프로펜과 같이 드셔도 괜찮아요."])
        self.assertIn("타이레놀은 해열진통제예요.", text)
        self.assertIn("식후에 드세요.", text)
        self.assertNotIn("괜찮아요", text)
        self.assertTrue(text.endswith(PHARMACIST_NOTICE))

    def test_strip_only_assertion(self):
        text, found = strip_assertions("네, 함께 복용 가능합니다!")
        self.assertEqual(text, PHARMACIST_NOTICE)
        self.assertEqual(len(found), 1)

    def test_strip_no_change(self):
        reply = "어떤 약을 드시고 계신가요?\n알려주시면 확인해 드릴게요."
        self.assertEqual(strip_assertions(reply), (reply, []))

    def test_polished_falls_back_to_draft(self):
        draft = "[추천] 타이레놀정500mg\n- 병용금기 확인 결과: 해당 없음 (안전을 의미하지 않음)"
        polished = "타이레놀을 추천드려요. 지금 드시는 약과 함께 드셔도 괜찮아요."
        text, found = guard_polished(polished, draft)
        self.assertEqual(text, draft)
        self.assertEqual(len(found), 1)

    def test_polished_kept_when_clean(self):
        draft = "[추천] 타이레놀정500mg"
        polished = "타이레놀정500mg을 추천드려요. 식후에 드세요."
        self.assertEqual(guard_polished(polished, draft), (polished, []))


class ConversationGuardTests(unittest.TestCase):
    def test_plan_reply_guarded_and_traced(self):
        from agents.llm import llm_client
        from agents.conversation.conversation_agent import ConversationalAgent

        llm_client.begin_turn()
        out = ConversationalAgent._guard_plan_reply("네, 타이레놀과 같이 드셔도 괜찮아요.")
        self.assertEqual(out, PHARMACIST_NOTICE)
        guarded = llm_client.turn_summary()["guarded"]
        self.assertEqual(guarded[0]["purpose"], "orchestrate_turn")



@patch.dict("os.environ", {"USE_LLM": "true", "OPENAI_API_KEY": "sk-test", "USE_LLM_ORCHESTRATOR": "true",
                           "USE_DE_VECTOR": "false", "USE_DE_GRAPH": "false"})
class EndToEndGuardTests(unittest.TestCase):
    """LLM이 단정 답변을 내도 사용자에게는 걸러져 나가고 trace에 남는다."""

    def test_llm_assertion_reply_is_blocked(self):
        from agents.llm import llm_client as L
        from agents.conversation.chat_service import create_chat, send_message
        from agents.core.config import load_config

        plan = {"is_off_topic": False, "is_emergency": False, "symptoms": [], "current_drug_names": [],
                "allergies": [], "conditions": [], "slots_answered": [], "run_recommendation": False,
                "reply": "네, 일반적으로 함께 복용할 수 있어요. 어떤 증상이 있으신가요?", "reasoning": "test"}
        content = json.dumps(plan, ensure_ascii=False)

        class Client:
            chat = SimpleNamespace(completions=SimpleNamespace(
                create=lambda **kw: SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])))

        bundle, _ = create_chat(load_config())
        with patch.object(L, "_client", return_value=Client()), self.assertLogs("pillmate.llm", "WARNING"):
            bundle, reply, _, _, trace = send_message(bundle, "안녕하세요 상담하고 싶어요")
        self.assertNotIn("함께 복용할 수 있어요", reply)
        self.assertIn(PHARMACIST_NOTICE, reply)
        self.assertEqual(trace["llm"]["guarded"][0]["purpose"], "orchestrate_turn")


if __name__ == "__main__":
    unittest.main()
